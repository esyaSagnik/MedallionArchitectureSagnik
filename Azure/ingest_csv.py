"""Turn bronze CSV blobs into cleaned silver CSV and gold profile JSON blobs."""

import argparse
import csv
import io
import json
import math
from collections import Counter
from pathlib import PurePosixPath

from Azure.blob_storage import get_blob_container
from Azure.cosmos_layers import write_layers_to_cosmos


def unique_headers(raw_headers):
    headers = []
    counts = Counter()
    for index, raw_header in enumerate(raw_headers, start=1):
        base = (raw_header or "").strip() or f"column_{index}"
        counts[base] += 1
        headers.append(base if counts[base] == 1 else f"{base}_{counts[base]}")
    return headers


def profile_column(values):
    present = [value for value in values if value != ""]
    result = {
        "non_empty": len(present),
        "distinct": len(set(present)),
        "top_values": [
            {"value": value, "count": count}
            for value, count in Counter(present).most_common(10)
        ],
    }
    numeric_values = []
    for value in present:
        try:
            number = float(value)
        except ValueError:
            break
        if not math.isfinite(number):
            break
        numeric_values.append(number)
    else:
        if numeric_values:
            result["numeric"] = {
                "min": min(numeric_values),
                "max": max(numeric_values),
                "sum": sum(numeric_values),
                "mean": sum(numeric_values) / len(numeric_values),
            }
    return result


def ingest_blob(container, bronze_name):
    raw_bytes = container.get_blob_client(bronze_name).download_blob().readall()
    try:
        source_text = raw_bytes.decode("utf-8-sig")
        reader = csv.reader(io.StringIO(source_text, newline=""))
        raw_headers = next(reader)
    except (UnicodeDecodeError, csv.Error, StopIteration) as exc:
        raise ValueError(f"{bronze_name} is not a readable CSV with a header") from exc

    headers = unique_headers(raw_headers)
    bronze_rows = []
    rows = []
    for row in reader:
        raw_row = (row + [""] * len(headers))[: len(headers)]
        bronze_rows.append(raw_row)
        cleaned = [(value or "").strip() for value in raw_row]
        if any(cleaned):
            rows.append(cleaned)

    silver_buffer = io.StringIO(newline="")
    writer = csv.writer(silver_buffer, lineterminator="\n")
    writer.writerow(headers)
    writer.writerows(rows)
    silver_name = f"silver/{PurePosixPath(bronze_name).stem}.csv"
    container.get_blob_client(silver_name).upload_blob(
        silver_buffer.getvalue().encode("utf-8"),
        overwrite=True,
        content_type="text/csv; charset=utf-8",
    )

    profiles = {
        header: profile_column([row[index] for row in rows])
        for index, header in enumerate(headers)
    }
    gold = {
        "source_bronze_blob": bronze_name,
        "silver_blob": silver_name,
        "row_count": len(rows),
        "column_count": len(headers),
        "columns": profiles,
    }
    gold_name = f"gold/{PurePosixPath(bronze_name).stem}_profile.json"
    container.get_blob_client(gold_name).upload_blob(
        json.dumps(gold, indent=2, ensure_ascii=False).encode("utf-8"),
        overwrite=True,
        content_type="application/json; charset=utf-8",
    )
    cosmos_counts = write_layers_to_cosmos(
        headers=headers,
        bronze_rows=bronze_rows,
        silver_rows=rows,
        dataset=PurePosixPath(bronze_name).stem,
        source_blob=bronze_name,
    )
    return silver_name, gold_name, len(rows), cosmos_counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "blob_names",
        nargs="*",
        help="Specific bronze blob names to process; defaults to all bronze/*.csv blobs",
    )
    args = parser.parse_args()
    container = get_blob_container()
    bronze_names = args.blob_names or [
        blob.name
        for blob in container.list_blobs(name_starts_with="bronze/")
        if blob.name.lower().endswith(".csv")
    ]
    if not bronze_names:
        parser.error("No bronze CSV blobs found; upload a CSV first")

    for bronze_name in bronze_names:
        silver_name, gold_name, row_count, cosmos_counts = ingest_blob(
            container, bronze_name
        )
        print(
            f"Ingested {bronze_name}: {row_count} rows -> "
            f"{silver_name}, {gold_name}; "
            f"Cosmos bronze/silver/gold items: {cosmos_counts}"
        )


if __name__ == "__main__":
    main()
