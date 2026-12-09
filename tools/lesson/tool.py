"""工具契约：说明、参数、content、details。失败就抛错。"""


class Tool:
    def __init__(self, name, label, description, parameters, execute):
        self.name = name
        self.label = label
        self.description = description
        self.parameters = parameters
        self._execute = execute

    def execute(self, arguments):
        return self._execute(arguments)


def run_tool(tool, arguments):
    """运行时把抛错标成 isError，再把错误文本交回模型。"""
    try:
        result = tool.execute(arguments)
    except Exception as error:
        return {
            "isError": True,
            "content": [{"type": "text", "text": str(error)}],
            "details": {},
        }
    return {"isError": False, **result}


def text_of(result):
    return "\n".join(block["text"] for block in result["content"] if block["type"] == "text")
