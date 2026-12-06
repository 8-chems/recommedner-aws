"""FastAPI service. Champion comes from the registry; MODEL_BUNDLE overrides it."""
import hmac
import os
import time
import uuid
from collections import deque
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import config
from ..experiments.assignment import assign
from ..monitoring.logs import emf, get_logger, pseudonym
from ..registry.local import Registry
from ..streaming.kinesis import publish_kinesis
from ..streaming.local import publish
from ..streaming.schema import InvalidEvent, validate_event
from ..streaming.store import DynamoStore, SQLiteStore
from .bundle import Recommender

log = get_logger()


class RecRequest(BaseModel):
    user_id: int = Field(ge=1)
    k: int = Field(10, ge=1, le=100)
    unavailable_items: list[int] = Field(default_factory=list, max_length=1000)


def default_store():
    if table := os.getenv("FEATURE_TABLE"):
        import boto3
        return DynamoStore(boto3.resource("dynamodb").Table(table))
    return SQLiteStore(config.artifacts() / "features.db")


def create_app(champion=None, challenger=None, experiment=None, store=None) -> FastAPI:
    cfg = config.load()
    env = os.getenv("RECSYS_ENV", "dev")
    experiment = experiment if experiment is not None else config.load("experiment")
    if champion is None:
        path = os.getenv("MODEL_BUNDLE", "")
        if not path:
            record = Registry(config.artifacts() / "registry.json", env).champion()
            path = record["artifact"] if record else ""
        if path and Path(path).exists():
            champion = Recommender(Path(path), cfg["serving"])
    if challenger is None and os.getenv("CHALLENGER_BUNDLE"):
        challenger = Recommender(Path(os.environ["CHALLENGER_BUNDLE"]), cfg["serving"])
    store = store or default_store()
    api_key = os.getenv("API_KEY")
    if env == "prod" and not api_key:
        raise RuntimeError("API_KEY is required when RECSYS_ENV=prod")
    latencies: deque = deque(maxlen=1000)
    counters = {"requests": 0, "errors": 0}
    app = FastAPI(title="Recommendation API", version="2.0")

    @app.middleware("http")
    async def observe(request: Request, call_next):
        request.state.request_id = str(uuid.uuid4())
        request.state.fields = {}
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.error("unhandled error", exc_info=True,
                      extra={"fields": {"request_id": request.state.request_id}})
            response = JSONResponse({"detail": "internal error",
                                     "request_id": request.state.request_id}, 500)
        ms = (time.perf_counter() - start) * 1000
        latencies.append(ms)
        counters["requests"] += 1
        counters["errors"] += response.status_code >= 500
        if os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
            print(emf("Recsys/API", {"LatencyMs": ms, "Errors": int(response.status_code >= 500)},
                      {"Environment": env}), flush=True)
        response.headers["X-Request-ID"] = request.state.request_id
        route = request.scope.get("route")  # template, so user ids never reach the logs
        log.info("request", extra={"fields": {
            "request_id": request.state.request_id, "route": getattr(route, "path", "unmatched"),
            "status": response.status_code, "latency_ms": round(ms, 2), **request.state.fields}})
        return response

    def auth(x_api_key: str | None = Header(None)):
        if api_key and not hmac.compare_digest((x_api_key or "").encode(), api_key.encode()):
            raise HTTPException(401, "invalid API key")

    def recommend(request: Request, body: RecRequest):
        if champion is None:
            raise HTTPException(503, "no champion model is loaded")
        group = assign(body.user_id, experiment) if challenger else None
        model = challenger if group == "treatment" else champion
        try:
            recent = store.recent_items(body.user_id, model.meta["params"]["history"])
        except Exception:
            log.warning("feature store unavailable", exc_info=True)
            recent = []
        result = model.recommend(body.user_id, body.k, recent, body.unavailable_items)
        info = {"model_version": model.version, "experiment_id": experiment["id"] if group else None,
                "experiment_group": group, "candidate_count": result["candidate_count"],
                "user_pseudonym": pseudonym(body.user_id)}
        request.state.fields = info
        return {"request_id": request.state.request_id, "user_id": body.user_id,
                "model_version": model.version, "experiment_id": info["experiment_id"],
                "group": group, "strategy": result["strategy"], "items": result["items"]}

    @app.get("/health")
    def health(response: Response):
        if champion is None:
            response.status_code = 503
        ordered = sorted(latencies)
        return {"status": "ok" if champion else "no_model", "requests": counters["requests"],
                "errors": counters["errors"],
                "p95_latency_ms": ordered[int(0.95 * (len(ordered) - 1))] if ordered else None}

    @app.get("/recommendations/{user_id}", dependencies=[Depends(auth)])
    def get_recs(user_id: int, request: Request, k: int = 10):
        if user_id < 1 or not 1 <= k <= 100:
            raise HTTPException(422, "user_id must be >= 1 and k within 1..100")
        return recommend(request, RecRequest(user_id=user_id, k=k))

    @app.post("/recommendations", dependencies=[Depends(auth)])
    def post_recs(body: RecRequest, request: Request):
        return recommend(request, body)

    @app.post("/events", status_code=202, dependencies=[Depends(auth)])
    def post_event(event: dict):
        """Kinesis when EVENT_STREAM is set, otherwise the local file queue."""
        try:
            validate_event(event)
        except InvalidEvent as err:
            raise HTTPException(422, str(err)) from None
        if stream := os.getenv("EVENT_STREAM"):
            import boto3
            publish_kinesis(boto3.client("kinesis"), stream, [event])
        else:
            publish(config.artifacts() / "queue" / "events.jsonl", [event])
        return {"accepted": True}

    @app.get("/models/current", dependencies=[Depends(auth)])
    def current():
        if champion is None:
            raise HTTPException(404, "no champion model is loaded")
        keys = ("model_name", "model_version", "dataset_version", "data_source", "git_commit",
                "mlflow_run_id", "metrics")
        return {k: champion.meta.get(k) for k in keys}

    @app.get("/experiments/{experiment_id}", dependencies=[Depends(auth)])
    def get_experiment(experiment_id: str):
        if experiment_id != experiment["id"]:
            raise HTTPException(404, "unknown experiment")
        return {k: experiment[k] for k in ("id", "enabled", "start", "end", "allocation", "min_days")}

    return app
