"""ASGI and AWS Lambda entry point: uvicorn recsys.serving.main:app."""
from .app import create_app

app = create_app()

try:  # only installed in the Lambda image
    from mangum import Mangum
    handler = Mangum(app)
except ImportError:
    handler = None
