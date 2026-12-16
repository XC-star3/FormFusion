from .config import SKILL


def entries():
    return {
        x.relative_to(SKILL).as_posix(): x
        for x in SKILL.rglob("*")
        if x.is_file() and x.suffix in (".md", ".json")
    }


def read(topic):
    data = entries()
    if topic not in data:
        raise ValueError("Unknown topic. Use knowledge.list")
    return data[topic].read_text("utf-8")
