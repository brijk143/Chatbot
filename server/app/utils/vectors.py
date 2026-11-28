"""
The vector maths behind document search.

The whole of "semantic search" is two ideas:

  1. An embedding model turns a piece of text into a list of numbers - a
     point in a 1024-dimensional space. Texts that MEAN similar things end
     up near each other, even with no words in common.

  2. "Near" means the angle between them is small. The cosine of that angle
     runs from 1.0 (identical direction) down to -1.0 (opposite).

Cosine similarity is normally written:

      cos(a, b) = (a . b) / (|a| * |b|)

but if both vectors are already scaled to length 1, the divisor is 1 and
the formula collapses to a plain dot product. So we normalise ONCE when a
vector enters the system, and from then on comparing a question against
every chunk we own is a single matrix multiply.
"""
import numpy as np


def normalise(vector: list[float]) -> list[float]:
    """
    Scale a vector to length 1, keeping its direction.

    Called in exactly one place - cohere_service, where embeddings enter the
    app - so the indexing path and the search path can never disagree about
    whether it was applied. That disagreement is the one way this design
    breaks, and it breaks silently: you still get results, just wrong ones.
    """
    array = np.asarray(vector, dtype=np.float32)
    length = float(np.linalg.norm(array))

    # A zero vector has no direction to preserve, and dividing by zero would
    # fill it with NaN - which would then poison every score it touches.
    if length == 0.0:
        return array.tolist()

    return (array / length).tolist()


def cosine_scores(matrix: np.ndarray, query: np.ndarray) -> np.ndarray:
    """
    Score every row of `matrix` against `query`. Both must already be normalised.

    matrix is (n_chunks, 1024), query is (1024,), and the result is (n_chunks,)
    where element i is how similar chunk i is to the question.

    This single line is the entire search. numpy hands the multiply to BLAS,
    so a few hundred chunks are scored in well under a millisecond.
    """
    return matrix @ query


def to_matrix(vectors: list[list[float]]) -> np.ndarray:
    """Stack stored embeddings into one array ready for cosine_scores()."""
    return np.asarray(vectors, dtype=np.float32)
