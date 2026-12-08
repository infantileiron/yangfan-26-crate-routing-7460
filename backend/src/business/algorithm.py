from .classifier import train_classifier
from .handoff import routing


def analyze(rows, parameter):
    pending, classes, probabilities, metrics = train_classifier(rows)
    output = routing(pending, classes, probabilities, parameter)
    uncertain = sum(row["decision"] == "人工复测" for row in output)
    metrics.append(("人工复测筐数", uncertain))
    return {
        "rows": output, "summary": f"{len(output)} 个返仓筐，{uncertain} 个需人工复测。",
        "metrics": [{"label": name, "value": round(float(value), 5)} for name, value in metrics],
        "notes": ["仅使用返仓台架的四种测量，不根据站点身份分线。", "低置信度筐须核查原始测量后再分线。"],
    }
