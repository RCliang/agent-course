from lesson.fixtures import NORMAL_ROWS, snapshot
from lesson.mcp_serve import serve
from lesson.read_metric_spec import create_read_metric_spec_tool


def main():
    serve("metrics", [create_read_metric_spec_tool(snapshot(NORMAL_ROWS))])


if __name__ == "__main__":
    main()
