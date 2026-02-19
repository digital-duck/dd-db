"""
Google BigQuery adapter for dd-db.

Requires: ``pip install dd-db[bigquery]``

BigQuery uses its own query syntax (standard SQL). No password needed —
authentication is via Application Default Credentials (ADC) or a service
account key file.

Example::

    from dd_db.adapters.bigquery import BigQueryDB

    # Uses Application Default Credentials (gcloud auth application-default login)
    db = BigQueryDB(project="my-gcp-project", dataset="analytics")

    # Or service account key file
    db = BigQueryDB(
        project="my-gcp-project",
        dataset="analytics",
        credentials_path="/path/to/sa-key.json",
    )

    with db:
        df = db.run_query("SELECT * FROM orders WHERE DATE(created_at) = CURRENT_DATE()")
        print(db.list_tables())
"""

from typing import Any, Dict, List, Optional

import pandas as pd

from dd_db.base import BaseDB
from dd_db.models import ColumnInfo, ConnectionInfo, TableSchema


class BigQueryDB(BaseDB):
    """
    Google BigQuery adapter using google-cloud-bigquery.

    Args:
        project:          GCP project ID.
        dataset:          Default BigQuery dataset (used for list_tables / get_schema).
        credentials_path: Optional path to service account JSON key file.
                          If omitted, uses Application Default Credentials.
        location:         BigQuery location (default ``"US"``).
        **kwargs:         Extra kwargs forwarded to ``bigquery.Client()``.
    """

    def __init__(
        self,
        project: str,
        dataset: str = "",
        credentials_path: str = "",
        location: str = "US",
        **kwargs: Any,
    ) -> None:
        self.project = project
        self.dataset = dataset
        self._credentials_path = credentials_path
        self.location = location
        self._extra = kwargs
        self._client = None

    def connect(self) -> None:
        try:
            from google.cloud import bigquery
        except ImportError:
            raise ImportError(
                "google-cloud-bigquery is required for BigQueryDB. "
                "Install with: pip install dd-db[bigquery]"
            )
        kw: Dict[str, Any] = dict(project=self.project, **self._extra)
        if self._credentials_path:
            from google.oauth2 import service_account
            kw["credentials"] = service_account.Credentials.from_service_account_file(
                self._credentials_path
            )
        self._client = bigquery.Client(**kw)

    def disconnect(self) -> None:
        if self._client:
            self._client.close()
            self._client = None

    def _ensure_connected(self):
        if self._client is None:
            self.connect()
        return self._client

    def run_query(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> pd.DataFrame:
        from google.cloud import bigquery
        client = self._ensure_connected()
        job_config = bigquery.QueryJobConfig()
        if params:
            job_config.query_parameters = [
                bigquery.ScalarQueryParameter(k, "STRING", str(v))
                for k, v in params.items()
            ]
        job = client.query(sql, job_config=job_config, location=self.location)
        return job.result().to_dataframe()

    def list_tables(self, schema: Optional[str] = None) -> List[str]:
        dataset = schema or self.dataset
        client = self._ensure_connected()
        tables = client.list_tables(f"{self.project}.{dataset}")
        return sorted(t.table_id for t in tables)

    def get_schema(
        self,
        table_name: str,
        schema: Optional[str] = None,
    ) -> TableSchema:
        dataset = schema or self.dataset
        client = self._ensure_connected()
        ref = client.get_table(f"{self.project}.{dataset}.{table_name}")
        columns = [
            ColumnInfo(
                name=f.name,
                data_type=f.field_type,
                nullable=(f.mode != "REQUIRED"),
                primary_key=False,
            )
            for f in ref.schema
        ]
        return TableSchema(
            table_name=table_name,
            schema_name=dataset,
            columns=columns,
            row_count=ref.num_rows,
        )

    def test_connection(self) -> bool:
        try:
            client = self._ensure_connected()
            list(client.list_datasets(max_results=1))
            return True
        except Exception:
            return False

    def connection_info(self) -> ConnectionInfo:
        return ConnectionInfo(
            adapter="BigQuery",
            database=self.dataset,
            extra={"project": self.project, "location": self.location},
        )
