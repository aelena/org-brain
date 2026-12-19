"""Loading domain packs from a directory and resolving their ``imports``.

Inheritance (docs/architecture.md, Domain packs): what a pack declares replaces what it
inherits, key by key.

- ``parsers`` merge by ``match``: a rule with the same ``match`` replaces the
  inherited one. The pack's own rules come first, so on a tie in specificity
  the inheriting pack wins.
- ``requires_parsers`` merge by name; two ranges for the same parser are
  intersected (``>=1.2,<2`` and ``>=1.4`` give ``>=1.2,<2,>=1.4``). If no
  installed version satisfies both, the pack does not compile.
- ``relations`` merge by name, ``retrieval`` field by field (only the fields a
  pack writes), ``eval`` is the leaf pack's own.
- Taxonomies, extraction instructions and structural rules accumulate, the
  imported ones first. The ontology is the leaf's, which imports its parents'
  through LinkML.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError

from company_brain.errors import ConfigError
from company_brain.packs.model import DomainPack, EvalSpec, ParserRule, RelationTuning, RetrievalProfile
from company_brain.packs.structural import StructuralRules, load_structural


@dataclass
class ResolvedPack:
    """A pack with everything it inherits already merged in."""

    pack: DomainPack
    directory: Path
    chain: list[DomainPack]
    """Root first, this pack last."""
    requires_parsers: dict[str, str]
    parsers: list[ParserRule]
    relations: dict[str, RelationTuning]
    retrieval: RetrievalProfile
    eval: EvalSpec
    ontology_path: Path
    taxonomy_paths: list[Path]
    extraction_prompt: str
    structural: StructuralRules
    sources: dict[str, Path] = field(default_factory=dict)
    """Pack name -> directory, for every pack in the chain."""

    @property
    def ref(self) -> str:
        return self.pack.ref


class PackRepository:
    """Packs live in ``<root>/<name>/pack.yaml``; an import ``core@1`` is ``<root>/core`` at major 1."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def names(self) -> list[str]:
        return sorted(p.parent.name for p in self.root.glob("*/pack.yaml"))

    def read(self, name: str) -> DomainPack:
        path = self.root / name / "pack.yaml"
        if not path.is_file():
            raise ConfigError(f"pack {name!r} not found in {self.root}")
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            pack = DomainPack.model_validate(data)
        except (yaml.YAMLError, ValidationError) as exc:
            raise ConfigError(f"invalid {path}: {exc}") from exc
        if pack.name != name:
            raise ConfigError(f"{path} declares name {pack.name!r}; the directory says {name!r}")
        return pack

    def resolve(self, ref: str) -> ResolvedPack:
        """Resolve ``name``, ``name@major`` or ``name@X.Y.Z`` with all its imports."""
        name, _, wanted = ref.partition("@")
        pack = self.read(name)
        _check_version(pack, wanted, ref)
        chain = self._chain(pack, seen=[])
        return _merge(chain, {p.name: self.root / p.name for p in chain})

    def _chain(self, pack: DomainPack, seen: list[str]) -> list[DomainPack]:
        if pack.name in seen:
            raise ConfigError(f"import cycle: {' -> '.join([*seen, pack.name])}")
        chain: list[DomainPack] = []
        for imp in pack.imports:
            name, _, major = imp.partition("@")
            parent = self.read(name)
            _check_version(parent, major, f"{pack.name} imports {imp}")
            for p in self._chain(parent, [*seen, pack.name]):
                if p.name not in {c.name for c in chain}:
                    chain.append(p)
        return [*chain, pack]


def _check_version(pack: DomainPack, wanted: str, context: str) -> None:
    if not wanted:
        return
    if wanted.isdigit():
        if pack.major != int(wanted):
            raise ConfigError(f"{context}: found {pack.ref}, a different major version")
    elif pack.version != wanted:
        raise ConfigError(f"{context}: found {pack.ref}")


def _merge(chain: list[DomainPack], dirs: dict[str, Path]) -> ResolvedPack:
    leaf = chain[-1]
    requires: dict[str, str] = {}
    relations: dict[str, RelationTuning] = {}
    retrieval = RetrievalProfile().model_dump()
    rules: list[ParserRule] = []
    taxonomies: list[Path] = []
    prompts: list[str] = []
    structural = StructuralRules()
    for pack in chain:
        directory = dirs[pack.name]
        for name, spec in pack.requires_parsers.items():
            requires[name] = f"{requires[name]},{spec}" if name in requires else spec
        relations.update(pack.relations)
        retrieval.update(pack.retrieval.model_dump(include=pack.retrieval.model_fields_set))
        own = {r.key() for r in pack.parsers}
        rules = [*pack.parsers, *(r for r in rules if r.key() not in own)]
        taxonomies += [directory / t for t in pack.taxonomies]
        prompt = directory / pack.extraction_prompt
        if prompt.is_file():
            prompts.append(prompt.read_text(encoding="utf-8").strip())
        structural = StructuralRules(
            rules=[*structural.rules, *load_structural(directory / pack.structural).rules]
        )
    leaf_dir = dirs[leaf.name]
    return ResolvedPack(
        pack=leaf,
        directory=leaf_dir,
        chain=chain,
        requires_parsers=requires,
        parsers=rules,
        relations=relations,
        retrieval=RetrievalProfile.model_validate(retrieval),
        eval=leaf.eval,
        ontology_path=leaf_dir / leaf.ontology,
        taxonomy_paths=taxonomies,
        extraction_prompt="\n\n".join(prompts),
        structural=structural,
        sources=dirs,
    )
