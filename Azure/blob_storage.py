import os

from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import BlobServiceClient


DEFAULT_CONNECTION_STRING = (
    "DefaultEndpointsProtocol=http;"
    "AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
)
CONTAINER_NAME = os.getenv("AZURE_STORAGE_CONTAINER", "day2-demo")


def get_blob_container():
    connection_string = os.getenv(
        "AZURE_STORAGE_CONNECTION_STRING", DEFAULT_CONNECTION_STRING
    )
    container = BlobServiceClient.from_connection_string(
        connection_string
    ).get_container_client(CONTAINER_NAME)
    try:
        container.create_container()
    except ResourceExistsError:
        pass
    return container
