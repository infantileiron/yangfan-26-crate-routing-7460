from collections import Counter

from sklearn.ensemble import ExtraTreesClassifier
from sklearn.metrics import f1_score, recall_score

FEATURES = ("mass_delta", "residue", "rebound", "corner_gap")


def train_classifier(rows):
    fit = [row for row in rows if row["split"] == "参考"]
    holdout = [row for row in rows if row["split"] == "留出"]
    pending = [row for row in rows if row["split"] == "待处理"]
    track_names = {"可叠放", "先清洗", "锁扣返修"}
    if not pending:
        raise ValueError("请上传至少一个待分线周转筐。")
    for samples, minimum in ((fit, 10), (holdout, 4)):
        counts = Counter(row["track"] for row in samples)
        if counts.keys() != track_names or any(value < minimum for value in counts.values()):
            raise ValueError("每种分线至少需要 10 个参考筐与 4 个留出筐，均需填写人工分线。")

    def data(samples):
        return [[row[key] for key in FEATURES] for row in samples]

    model = ExtraTreesClassifier(n_estimators=150, min_samples_leaf=3, class_weight="balanced",
                                 random_state=261129, n_jobs=1)
    model.fit(data(fit), [row["track"] for row in fit])
    expected = [row["track"] for row in holdout]
    predicted = model.predict(data(holdout))
    recalls = recall_score(expected, predicted, labels=model.classes_, average=None)
    metrics = [("留出宏 F1", f1_score(expected, predicted, average="macro")),
               *[(f"{name}召回", score) for name, score in zip(model.classes_, recalls)]]
    return pending, model.classes_, model.predict_proba(data(pending)), metrics
