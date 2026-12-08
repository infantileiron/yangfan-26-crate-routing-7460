LANES = ("可叠放", "先清洗", "锁扣返修", "人工复测")


def routing(rows, classes, probabilities, threshold):
    output = []
    for row, scores in zip(rows, probabilities):
        highest = int(scores.argmax())
        candidate, probability = str(classes[highest]), float(scores[highest])
        output.append({"sample_id": row["sample_id"], "prediction": candidate,
                       "confidence": round(probability, 5),
                       "decision": candidate if probability >= threshold else "人工复测"})
    return sorted(output, key=lambda row: (LANES.index(row["decision"]), -row["confidence"], row["sample_id"]))


def project_handoff(result):
    rows = result["rows"]
    queues = {lane: [{"crate": row["sample_id"], "top_probability": row["confidence"]}
                     for row in rows if row["decision"] == lane] for lane in LANES}
    return {"rows": rows, "lane_queues": queues, "auto_routed": len(rows) - len(queues["人工复测"])}
