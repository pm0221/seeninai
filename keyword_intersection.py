from chroma_memory import ChromaMemory

def get_intersection_keywords(memory: ChromaMemory,
                              min_companies: int = 2,
                              companies: list = None) -> list:
    """
    Find keywords appearing across 2+ company websites from the CURRENT run only.
    Never mixes in unrelated companies from previous runs stored in ChromaDB.
    Returns up to 200 keywords sorted by cross-site occurrence count.
    """
    print(f"\n[Phase 3] Finding intersection keywords...")
    target_companies = [c for c in (companies or memory.get_all_companies()) if c]
    print(f"  Companies in scope ({len(target_companies)}): {target_companies}")

    keyword_map = {}
    ordered_union = []
    seen_union = set()
    for company in target_companies:
        kws = memory.get_keywords_by_company(company)
        for kw in kws:
            kl = kw.lower().strip()
            if not kl:
                continue
            keyword_map.setdefault(kl, set()).add(company)
            if kl not in seen_union:
                seen_union.add(kl)
                ordered_union.append(kl)

    # Keywords appearing in 2+ of the current run's company sites
    intersection = sorted(
        [kw for kw, comps in keyword_map.items()
         if len(comps) >= min_companies],
        key=lambda kw: len(keyword_map[kw]),
        reverse=True
    )

    # If intersection is small (< 30), backfill from current sites' top keywords up to 200
    if len(intersection) < 30 and ordered_union:
        inter_set = set(intersection)
        for kw in ordered_union:
            if kw not in inter_set:
                intersection.append(kw)
                inter_set.add(kw)
            if len(intersection) >= 200:
                break

    intersection = intersection[:200]

    print(f"  Total unique keywords (current run) : {len(keyword_map)}")
    print(f"  Intersection keywords               : {len(intersection)}")
    if intersection:
        print(f"  Top 10: {intersection[:10]}")
    return intersection
