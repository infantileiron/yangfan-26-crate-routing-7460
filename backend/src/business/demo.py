from random import Random

TRACKS = ("可叠放", "先清洗", "锁扣返修")


def demo_rows():
    rng = Random(261129)
    rows = []
    for split, tag, count in (("参考", "T", 240), ("留出", "H", 75), ("待处理", "P", 7)):
        for idx in range(count):
            track = TRACKS[idx % len(TRACKS)]
            if tag == "P":
                mass, residue, rebound, gap = [
                    (10, 8, 10, 2), (220, 83, 10, 3), (66, 15, 2, 12),
                    (130, 36, 6, 5), (300, 90, 2, 14), (220, 15, 11, 2), (170, 45, 9, 4),
                ][idx]
                track = None
            else:
                mass, residue, rebound, gap = [
                    (rng.uniform(-15, 270), rng.uniform(0, 38), rng.uniform(6, 13), rng.uniform(0.5, 5)),
                    (rng.uniform(28, 410), rng.uniform(31, 95), rng.uniform(5.5, 14), rng.uniform(1, 6)),
                    (rng.uniform(-20, 320), rng.uniform(3, 69), rng.uniform(0.4, 7), rng.uniform(5, 16)),
                ][idx % 3]
            rows.append(dict(sample_id=f"QL-{tag}{idx+1:02d}", split=split, track=track, mass_delta=mass,
                             residue=residue, rebound=rebound, corner_gap=gap))
    return rows
