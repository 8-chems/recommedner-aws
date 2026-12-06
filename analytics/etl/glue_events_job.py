"""AWS Glue (Spark) job: bronze JSON events -> deduplicated, pseudonymised Parquet.
NOT executed or tested here (needs Glue). Args: --BUCKET --PSEUDONYM_KEY_SSM
Use the same key as the API so pseudonyms match."""
import hashlib
import hmac
import sys

import boto3
from awsglue.utils import getResolvedOptions
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import StringType

args = getResolvedOptions(sys.argv, ["BUCKET", "PSEUDONYM_KEY_SSM"])
key = boto3.client("ssm").get_parameter(Name=args["PSEUDONYM_KEY_SSM"], WithDecryption=True)[
    "Parameter"]["Value"].encode()
spark = SparkSession.builder.getOrCreate()
spark.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")
pseudo = F.udf(lambda u: hmac.new(key, str(u).encode(), hashlib.sha256).hexdigest()[:16], StringType())
types = ["impression", "click", "add_to_cart", "purchase", "recommendation_generated",
         "recommendation_dismissed"]
schema = ("event_id string, schema_version int, event_type string, user_id long, item_id long, "
          "timestamp double, value double, experiment_id string, `group` string, model_version string")
raw = (spark.read.schema(schema).option("recursiveFileLookup", "true")
       .json(f"s3://{args['BUCKET']}/bronze/events/"))
(raw.where((F.col("schema_version") == 1) & F.col("event_type").isin(types)
           & F.col("event_id").isNotNull() & F.col("user_id").isNotNull()
           & F.col("timestamp").isNotNull())
 .dropDuplicates(["event_id"])
 .withColumn("user_pseudonym", pseudo("user_id"))
 .withColumn("dt", F.from_unixtime("timestamp", "yyyy-MM-dd"))
 .drop("user_id", "schema_version")
 .write.mode("overwrite").partitionBy("dt")
 .parquet(f"s3://{args['BUCKET']}/analytics/recommendation_events/"))
