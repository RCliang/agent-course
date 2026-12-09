from lesson.read_file import read_file_tool
from lesson.tool import run_tool, text_of


def show(title, result):
    print(f"\n## {title}")
    print("isError: true" if result["isError"] else "isError: false")
    print(text_of(result))
    if not result["isError"] and result["details"]:
        print("details:")
        print(json_details(result["details"]))


def json_details(details):
    import json

    return json.dumps(details, ensure_ascii=False, indent=2)


def main():
    show("read_file · week.txt", run_tool(read_file_tool, {"path": "week.txt"}))
    show("read_file · missing.txt", run_tool(read_file_tool, {"path": "missing.txt"}))


if __name__ == "__main__":
    main()
