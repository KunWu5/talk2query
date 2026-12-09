# -*- coding: utf-8 -*-
from backend.vector_retrieval import rrf


def test_rrf_fuses_rankings():
    fused = rrf([[0, 1, 2], [2, 0, 3]], k=60)
    assert fused[0] in (0, 2)
    assert set(fused[:3]) == {0, 2, 1}
    assert len(fused) == 4
