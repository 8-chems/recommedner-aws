FROM apache/airflow:2.10.5-python3.12
COPY requirements.txt requirements-serving.txt /tmp/req/
RUN pip install --no-cache-dir "apache-airflow==2.10.5" -r /tmp/req/requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu