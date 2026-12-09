from lesson.aggregate import create_aggregate_tool
from lesson.describe_schema import describe_schema_tool
from lesson.fixtures import NORMAL_ROWS, snapshot
from lesson.mcp_serve import serve
from lesson.sample_rows import create_sample_rows_tool


def main():
    data = snapshot(NORMAL_ROWS)
    serve(
        "warehouse",
        [
            describe_schema_tool,
            create_aggregate_tool(data),
            create_sample_rows_tool(data),
        ],
    )


if __name__ == "__main__":
    main()
