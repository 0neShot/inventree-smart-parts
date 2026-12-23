"""
Finds the InvenTree category for the category of a distributor.

1. A learned mapping always wins.
2. Then a category with the same name.
3. Then the kind of part: both sides are looked up in category_kinds.py. If there is no
   category for the kind, the next more general one is used. Among several for the same
   kind, words such as SMD decide.
4. Then the category with the most words in common, for everything else.

If two categories fit equally well, the match is uncertain and names them, instead of
picking one: the category decides which parameters a part gets.
"""

import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Dict, FrozenSet, List, Optional, Tuple

from . import mapping_store
from .category_kinds import GROUPS, IGNORED, KINDS, SAME

logger = logging.getLogger("inventree_smart_parts.services.category")

# How much worse the next category must be if only the words are compared
CLEAR_LEAD = 10

Words = FrozenSet[str]


@dataclass
class CategoryMatch:
    """The category that fits, or the ones to choose from if that is not certain."""

    id: Optional[int] = None
    path: str = ""
    score: int = 0
    candidates: List[Dict] = field(default_factory=list)


# -----------------------------------------------------------------------------
#  Categories of InvenTree
# -----------------------------------------------------------------------------


def get_category_tree() -> List[Dict]:
    """
    Fetch all InvenTree categories as a flat list with full paths.

    They are not cached: the server and the worker would not notice new ones.
    """
    from part.models import PartCategory

    rows = {
        row["pk"]: row
        for row in PartCategory.objects.values(
            "pk", "name", "parent_id", "level", "structural"
        )
    }

    def path(row) -> List[str]:
        parent = rows.get(row["parent_id"])
        return [*(path(parent) if parent else []), row["name"]]

    tree = []
    for pk, row in rows.items():
        path_parts = path(row)
        tree.append(
            {
                "id": pk,
                "name": row["name"],
                "full_path": " > ".join(path_parts),
                "path_parts": path_parts,
                "level": row["level"],
                # Expose structural flag so callers never assign parts to
                # structural (group-header) categories.
                "structural": row["structural"],
                # Keep a reference for child-descent resolution
                "_parent_id": row["parent_id"],
            }
        )
    return tree


def get_all_categories_for_ui() -> List[Dict]:
    """Return all categories formatted for dropdown/select UI.

    Each entry includes a ``structural`` boolean so the frontend can render
    structural (group-header) categories as disabled non-selectable options.
    """
    categories = get_category_tree()
    return [
        {
            "id": c["id"],
            "name": c["full_path"],
            "structural": c.get("structural", False),
        }
        for c in sorted(categories, key=lambda x: x["full_path"])
    ]


# -----------------------------------------------------------------------------
#  Words
# -----------------------------------------------------------------------------

_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def _plain(text: str) -> str:
    """Lower case, without umlauts and punctuation."""
    return " ".join(re.findall(r"[^\W_]+", text.lower().translate(_FOLD)))


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


@lru_cache(maxsize=4096)
def _words(text: str, synonyms: Tuple[Tuple[str, str], ...] = ()) -> Words:
    """The words that matter, in singular. User synonyms are replaced first."""
    text = _plain(text)
    for source, target in (*synonyms, *SAME):
        text = re.sub(rf"\b{re.escape(source)}\b", target, text)
    words = (_singular(word) for word in text.split())
    return frozenset(word for word in words if len(word) > 1 and word not in IGNORED)


def _synonym_pairs(synonyms: Optional[Dict[str, str]]) -> Tuple[Tuple[str, str], ...]:
    """Prepare the synonyms of the user, the longest first."""
    pairs = {_plain(str(k)): _plain(str(v)) for k, v in (synonyms or {}).items()}
    return tuple(
        sorted(
            ((source, target) for source, target in pairs.items() if source and target),
            key=lambda pair: (-len(pair[0]), pair),
        )
    )


# -----------------------------------------------------------------------------
#  Kinds of parts
# -----------------------------------------------------------------------------


def _phrases() -> List[Tuple[str, Words, Tuple[str, ...]]]:
    """All phrases as (kind, whole words, parts of words)."""
    result = []
    for kind, entry in KINDS.items():
        for phrase in entry.phrases:
            parts = tuple(w[1:] for w in phrase.split() if w.startswith("~"))
            whole = " ".join(w for w in phrase.split() if not w.startswith("~"))
            result.append((kind, _words(whole), parts))
    return result


_PHRASES = _phrases()


def _levels(kind: str) -> List[List[str]]:
    """The kind and the more general ones, the closest first. A level can be a tie."""
    levels, seen = [[kind]], {kind}
    for level in levels:
        for name in level:
            for step in KINDS[name].more_general:
                new = [other for other in step.split("|") if other not in seen]
                if new:
                    seen.update(new)
                    levels.append(new)
    return levels


_LEVELS = {kind: _levels(kind) for kind in KINDS}
_FAMILY = {kind: {k for level in _LEVELS[kind] for k in level} for kind in KINDS}


def _find_kinds(leaf: Words, context: Words) -> Dict[str, Words]:
    """
    Return the kinds in the words as {kind: its words}.

    One word must be in the leaf, the others may be in a parent: "Capacitors > Ceramic".
    A phrase that is a part of a longer one does not count, and neither does
    "capacitor" for a word that also says "ceramic capacitor".
    """
    found = []
    for kind, whole, parts in _PHRASES:
        if not whole <= context:
            continue
        used = set(whole)
        for part in parts:
            hits = {word for word in context if part in word}
            if not hits:
                break
            used |= hits & leaf or hits
        else:
            if used & leaf:
                found.append((kind, frozenset(used)))
    kinds: Dict[str, Words] = {}
    for kind, used in found:
        if not any(
            used < other or (used == other and kind in _FAMILY[name] - {name})
            for name, other in found
        ):
            kinds[kind] = kinds.get(kind, frozenset()) | used
    return kinds


@dataclass(frozen=True)
class _Category:
    """What a path says: the kinds, and the words that name none of them."""

    words: Words
    leaf: Words
    kinds: FrozenSet[str]
    extra: Words


@lru_cache(maxsize=4096)
def _read_category(path: Tuple[str, ...], synonyms) -> _Category:
    """Read a category of InvenTree. Without a kind of its own it has its parent's."""
    leaf = _words(path[-1], synonyms)
    if len(path) == 1:
        parent = _Category(frozenset(), frozenset(), frozenset(), frozenset())
    else:
        parent = _read_category(path[:-1], synonyms)
    words = parent.words | leaf
    kinds = _find_kinds(leaf, words)
    used = frozenset().union(*kinds.values())
    if len(kinds) > 1:
        kinds.pop("ic", None)  # as in "Memory ICs"

    # "Connectors > Battery" are connectors, not batteries
    family = parent.kinds - GROUPS
    if family:
        kinds = {kind: w for kind, w in kinds.items() if _FAMILY[kind] & family}
        used = used if kinds else frozenset()
    if kinds:
        return _Category(words, leaf, frozenset(kinds), leaf - used)
    return _Category(words, leaf, parent.kinds, parent.extra | leaf)


def _read_distributor(path: List[Words]) -> Tuple[Optional[str], FrozenSet[str]]:
    """Return the kind of a distributor's category and the kinds of its parents."""
    context = frozenset().union(*path)
    parents: Dict[str, Words] = {}
    for i in range(1, len(path)):
        parents.update(_find_kinds(path[i - 1], frozenset().union(*path[:i])))

    kinds = _find_kinds(path[-1], context)
    if len(kinds) > 1:
        kinds.pop("ic", None)  # as in "Logic integrated circuits"
    if kinds:
        best = max(
            kinds,
            key=lambda kind: (
                bool(_FAMILY[kind] & (set(parents) - GROUPS)),
                len(kinds[kind]),
                len(_LEVELS[kind]),
            ),
        )
        return best, frozenset(parents)
    if len(path) > 1:
        return _read_distributor(path[:-1])
    return None, frozenset()


# -----------------------------------------------------------------------------
#  Matching
# -----------------------------------------------------------------------------


def find_category(
    distributor_category: str,
    threshold: int = 45,
    synonyms: Optional[Dict[str, str]] = None,
    learned: Optional[Dict[str, str]] = None,
) -> CategoryMatch:
    """
    Find the InvenTree category for a category of a distributor.

    Args:
        distributor_category: For example "Capacitors > Tantalum Capacitors"
        threshold: Lowest score (0-100) to accept
        synonyms: The synonyms of the user as {word of a distributor: own word}
        learned: {category of a distributor: path in InvenTree}
    """
    tree = get_category_tree()
    path = (learned or {}).get(distributor_category)
    if path:
        for cat in tree:
            if _normalize_path(str(path)) in (
                _normalize_path(cat["full_path"]),
                _normalize_path(cat["name"]),
            ):
                return CategoryMatch(cat["id"], cat["full_path"], 100)
        logger.warning(
            f"Learned category '{path}' for '{distributor_category}' does not exist"
        )

    pairs = _synonym_pairs(synonyms)
    # "/" also separates in some, but "Switches / Buttons" is one level
    names = [_words(part, pairs) for part in distributor_category.split(">")]
    names = [words for words in names if words]
    if not names:
        return CategoryMatch()

    cats = [(cat, _read_category(tuple(cat["path_parts"]), pairs)) for cat in tree]
    kind, parents = _read_distributor(names)
    match = (
        _match_name(cats, names[-1], kind)
        or _match_kind(cats, frozenset().union(*names), kind, parents)
        or _match_words(cats, names, kind, threshold)
    )
    if not match or match.score < threshold:
        return CategoryMatch()
    return match


def _match_name(cats, leaf: Words, kind: Optional[str]) -> Optional[CategoryMatch]:
    """A category with the same name, unless it is about something else."""
    same = [
        cat
        for cat, own in cats
        if own.leaf == leaf
        and not cat["structural"]
        and (kind in own.kinds or not own.kinds or kind is None)
    ]
    return _result(same, 100) if len(same) == 1 else None


def _match_kind(cats, words: Words, kind, parents) -> Optional[CategoryMatch]:
    """The category for the kind, or else for the next more general one."""
    for step, level in enumerate(_LEVELS.get(kind, [])):
        fitting = [(cat, own) for cat, own in cats if own.kinds & set(level)]
        if fitting:
            return _choose(cats, fitting, words, parents, max(95 - 10 * step, 50))
    return None


def _choose(cats, fitting, words, parents, score) -> CategoryMatch:
    """Pick one of several categories for the same kind."""
    if all(cat["structural"] for cat, _ in fitting):
        # Parts cannot be in these, but in the ones below
        ids = {cat["id"] for cat, _ in fitting}
        fitting = _below(cats, ids)
    fitting = [(cat, own) for cat, own in fitting if not cat["structural"]]

    def rank(item):
        _, own = item
        return (
            len(own.extra & words),
            -len(own.extra - words),
            bool(own.kinds & parents),
        )

    best = max(map(rank, fitting), default=None)
    top = [item for item in fitting if rank(item) == best]
    result = _common_branch(top) or top
    return _result([cat for cat, _ in result], score)


def _common_branch(items) -> list:
    """
    Pick one if all are below the same one of them.

    "Crystals & Oscillators > Crystals" is only about crystals. Otherwise the upper
    category is right for all.
    """
    paths = [cat["path_parts"] for cat, _ in items]
    for item in items:
        upper = item[0]["path_parts"]
        if all(path[: len(upper)] == upper for path in paths):
            fewest = min(len(own.kinds) for _, own in items)
            narrow = [i for i in items if len(i[1].kinds) == fewest]
            return narrow if len(narrow) == 1 else [item]
    return []


def _below(cats, ids) -> list:
    """All categories below the ones with these IDs."""
    ids = set(ids)
    result = []
    for cat, own in sorted(cats, key=lambda item: item[0]["level"]):
        if cat["_parent_id"] in ids:
            ids.add(cat["id"])
            result.append((cat, own))
    return result


def _match_words(cats, names, kind, threshold) -> Optional[CategoryMatch]:
    """The category with the most words in common, if one of a known kind does not fit."""
    words = frozenset().union(*names)
    scored = []
    for cat, own in cats:
        if cat["structural"] or (kind and own.kinds):
            continue
        score = 100 * (0.4 * _dice(words, own.words) + 0.6 * _dice(names[-1], own.leaf))
        if score >= threshold:
            scored.append((score, cat))
    if not scored:
        return None
    best = max(score for score, _ in scored)
    return _result([cat for s, cat in scored if s > best - CLEAR_LEAD], int(best))


def _dice(a: Words, b: Words) -> float:
    """How much two sets of words have in common, from 0 to 1."""
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def _result(cats: List[Dict], score: int) -> Optional[CategoryMatch]:
    if len(cats) == 1:
        return CategoryMatch(cats[0]["id"], cats[0]["full_path"], score)
    candidates = [
        {"id": cat["id"], "path": cat["full_path"]}
        for cat in sorted(cats, key=lambda cat: cat["full_path"])
    ]
    return CategoryMatch(score=score, candidates=candidates) if cats else None


# -----------------------------------------------------------------------------
#  Helpers
# -----------------------------------------------------------------------------


def get_default_category(name: str) -> Tuple[Optional[int], str]:
    """Return the ID and path of the category with this name, if there is one."""
    for cat in get_category_tree() if name else []:
        if cat["name"].lower() == name.lower():
            return cat["id"], cat["full_path"]
    return None, name


def _normalize_path(path: str) -> str:
    """
    Normalize a category path string for separator-independent comparison.

    Collapses all separator variants ('/', ' > ', '|', '\\') to a single
    canonical separator '>' and lowercases the result.  This lets stored
    paths like 'Capacitors/Ceramic' match InvenTree full_paths like
    'Capacitors > Ceramic'.
    """
    # Replace all common separator forms with '>'
    normalized = re.sub(r"\s*[>/|\\]\s*", ">", path.strip())
    return normalized.lower()


def learn_category_mapping(
    distributor_category: str,
    chosen_category_path: str,
) -> bool:
    """
    Remember a manual category correction for future imports.

    Args:
        distributor_category:  The raw distributor category string
                               (e.g. "Semiconductors > Voltage Regulators").
        chosen_category_path:  The InvenTree category path the user actually chose
                               (e.g. "Power > LDO Regulators").

    Returns:
        True on success, False on error.
    """
    if not distributor_category or not chosen_category_path:
        return False
    try:
        mapping_store.update(
            mapping_store.LEARNED_CATEGORIES,
            lambda mappings: {**mappings, distributor_category: chosen_category_path},
        )
        logger.info(
            f"Learned category mapping saved: '{distributor_category}' --- '{chosen_category_path}'"
        )
        return True
    except Exception as e:
        logger.error(f"Failed to save learned category mapping: {e}", exc_info=True)
        return False
