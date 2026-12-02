"""Write medallion layer rows to Cosmos DB containers."""

import hashlib
import os
from collections import defaultdict

from azure.cosmos import CosmosClient, PartitionKey


DEFAULT_COSMOS_KEY = (
    "C2y6yDjf5/R+ob0N8A7Cgv30VRDJIWEHLM+4QDU5DE2nQ9nDuVTqobD4b8mGGyPMbIZnqyMsEcaGQy67XIw/Jw=="
)
RESERVED_FIELDS = {"id", "category", "dataset", "source_blob", "source_row"}


def _database():
    client = CosmosClient(
        os.getenv("COSMOS_ENDPOINT", "http://localhost:8081"),
        credential=os.getenv("COSMOS_KEY", DEFAULT_COSMOS_KEY),
        enable_endpoint_discovery=False,
    )
    return client.create_database_if_not_exists(
        id=os.getenv("COSMOS_DATABASE", "day2_lab")
    )


def _container(database, layer):
    return database.create_container_if_not_exists(
        id=layer,
        partition_key=PartitionKey(path="/category"),
    )


def _typed_value(value):
    value = (value or "").strip()
    if not value:
        return None
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    try:
        if value.lstrip("+-").isdigit() and not (
            len(value.lstrip("+-")) > 1 and value.lstrip("+-").startswith("0")
        ):
            return int(value)
        number = float(value)
        if number == number and abs(number) != float("inf"):
            return number
    except ValueError:
        pass
    return value


def _document_fields(headers, row):
    fields = {}
    for header, value in zip(headers, row):
        field_name = f"csv_{header}" if header in RESERVED_FIELDS else header
        fields[field_name] = value
    return fields


def _upsert_layer(container, items, category):
    """Upsert items in Cosmos transactional batches (100 items maximum)."""
    for offset in range(0, len(items), 100):
        operations = [
            ("upsert", (item,), {}) for item in items[offset : offset + 100]
        ]
        container.execute_item_batch(
            batch_operations=operations,
            partition_key=category,
        )


def _gold_items(headers, rows, dataset, source_blob, dataset_key):
    """Aggregate the demand dataset by date and product for the gold layer."""
    if "Date" not in headers or "Product_ID" not in headers:
        return []

    positions = {header: index for index, header in enumerate(headers)}
    numeric_columns = []
    for index, header in enumerate(headers):
        values = [row[index] for row in rows if row[index] != ""]
        if values:
            try:
                for value in values:
                    float(value)
            except ValueError:
                continue
            numeric_columns.append(header)

    groups = defaultdict(list)
    for row in rows:
        key = (row[positions["Date"]], row[positions["Product_ID"]])
        groups[key].append(row)

    gold = []
    for (date, product_id), group_rows in sorted(groups.items()):
        item = {
            "id": f"{dataset_key[:12]}-g-{len(gold):07d}",
            "category": "gold",
            "dataset": dataset,
            "source_blob": source_blob,
            "Date": date,
            "Product_ID": product_id,
            "row_count": len(group_rows),
        }
        for column in numeric_columns:
            numbers = [float(row[positions[column]]) for row in group_rows
                       if row[positions[column]] != ""]
            if numbers:
                item[f"{column}_sum"] = sum(numbers)
                item[f"{column}_mean"] = sum(numbers) / len(numbers)
        gold.append(item)
    return gold


def write_layers_to_cosmos(headers, bronze_rows, silver_rows, dataset, source_blob):
    """Store CSV records as column-shaped Cosmos items in bronze/silver/gold."""
    database = _database()
    containers = {layer: _container(database, layer) for layer in ("bronze", "silver", "gold")}
    dataset_key = hashlib.sha256(source_blob.encode("utf-8")).hexdigest()

    for layer, rows in (("bronze", bronze_rows), ("silver", silver_rows)):
        items = []
        for row_number, row in enumerate(rows, start=1):
            item = {
                "id": f"{dataset_key[:12]}-{row_number:07d}",
                "category": layer,
                "dataset": dataset,
                "source_blob": source_blob,
                "source_row": row_number,
            }
            for field, value in _document_fields(headers, row).items():
                item[field] = _typed_value(value) if layer == "silver" else value
            items.append(item)
        _upsert_layer(containers[layer], items, layer)

    gold_items = _gold_items(headers, silver_rows, dataset, source_blob, dataset_key)
    _upsert_layer(containers["gold"], gold_items, "gold")
    return len(bronze_rows), len(silver_rows), len(gold_items)
