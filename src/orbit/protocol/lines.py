OUTPUT_TAIL_LINES = 10


def text_lines(text: str) -> list[str]:
    if not text:
        return []
    return [line.removesuffix("\r") for line in text.removesuffix("\n").split("\n")]


def output_tail(output: str) -> list[str]:
    return text_lines(output)[-OUTPUT_TAIL_LINES:]
