"""Valid index arguments of ACEtk methods.

ACEtk checks index arguments only in debug builds: in a release build an index
out of range reads past the end of the data or crashes the process. ENDFview
therefore calls an ACEtk method only when every argument has a known range.
The ranges below were taken from the index checks in the ACEtk sources
(``verifyIndex``, ``verifyDataIndex`` and similar); most ACEtk indices are
1-based.

``ACE_INDEX_RANGES`` maps an ACEtk class (``module.name``) to its index
arguments. A key is either ``"method:parameter"`` or just ``"parameter"`` (any
method of the class). A value is a function ``(owner, previous_arguments) ->
range`` or None when the range is not known.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

IndexRange = Callable[[Any, tuple[Any, ...]], range]


def _up_to(count: str) -> IndexRange:
    """1 … the value of the property ``count``."""
    return lambda owner, previous: range(1, int(getattr(owner, count)) + 1)


def _over(sequence: str) -> IndexRange:
    """1 … the length of the sequence property ``sequence``."""
    return lambda owner, previous: range(1, len(getattr(owner, sequence)) + 1)


def _reactions_with_elastic(owner: Any, previous: tuple[Any, ...]) -> range:
    """AND/ANDP blocks: the neutron AND block also holds elastic scattering at index 0."""
    count = int(owner.NR)
    return range(count + 1 - len(owner.data), count + 1)


def _outgoing_after_incident(owner: Any, previous: tuple[Any, ...]) -> range:
    """Outgoing energy index of a thermal inelastic distribution, for the incident index."""
    return range(1, int(owner.NIEB(previous[0])) + 1)


# blocks indexed over their data (BlockWithLocators)
_DATA: dict[str, IndexRange | None] = {"index": _over("data")}

ACE_INDEX_RANGES: dict[str, dict[str, IndexRange | None]] = {
    "ACEtk.ContinuousEnergyTable": {"index": _up_to("NTYPE")},
    "ACEtk.PhotonuclearTable": {"index": _up_to("NTYPE")},
    "ACEtk.PhotoatomicTable": {"index": _up_to("NSSH")},
    "ACEtk.Data": {"aw:index": _over("aw_array"), "iz:index": _over("iz_array"),
                   "nxs:index": _over("nxs_array"), "jxs:index": _over("jxs_array")},
    "ACEtk.continuous.AngularDistributionBlock": {"index": _reactions_with_elastic},
    "ACEtk.continuous.SecondaryParticleAngularDistributionBlock": {
        "index": _reactions_with_elastic},
    "ACEtk.continuous.CrossSectionBlock": _DATA,
    "ACEtk.continuous.PhotonProductionCrossSectionBlock": _DATA,
    "ACEtk.continuous.SecondaryParticleProductionCrossSectionBlock": _DATA,
    "ACEtk.continuous.EnergyDistributionBlock": {"index": _up_to("NR")},
    "ACEtk.continuous.SecondaryParticleEnergyDistributionBlock": _DATA,
    "ACEtk.continuous.DelayedNeutronPrecursorBlock": {"index": _up_to("NPCR")},
    "ACEtk.continuous.ProbabilityTableBlock": {"index": _up_to("N")},
    "ACEtk.continuous.ReactionNumberBlock": {"index": _up_to("NTR")},
    "ACEtk.continuous.ReactionQValueBlock": {"index": _up_to("NTR")},
    "ACEtk.continuous.FrameAndMultiplicityBlock": {"index": _up_to("NTR")},
    "ACEtk.continuous.MultiplicityReactionNumberBlock": {"index": _up_to("NYP")},
    "ACEtk.continuous.SecondaryParticleInformationBlock": {"index": _up_to("NTYPE")},
    "ACEtk.continuous.SecondaryParticleTypeBlock": {"index": _up_to("NTYPE")},
    "ACEtk.continuous.SecondaryParticleLocatorBlock": {
        "index": _up_to("NTYPE"), "particle": _up_to("NTYPE"),
        "LLOC:index": None, "locator:index": None},
    "ACEtk.photonuclear.SecondaryParticleLocatorBlock": {"index": _up_to("NTYPE")},
    "ACEtk.continuous.AngularDistributionData": {"index": _up_to("NE")},
    "ACEtk.continuous.AngleEnergyDistributionData": {"index": _up_to("NE")},
    "ACEtk.continuous.EnergyAngleDistributionData": {"index": _up_to("NE")},
    "ACEtk.continuous.KalbachMannDistributionData": {"index": _up_to("NE")},
    "ACEtk.continuous.OutgoingEnergyDistributionData": {"index": _up_to("NE")},
    "ACEtk.continuous.EquiprobableOutgoingEnergyBinData": {"index": _up_to("NE")},
    "ACEtk.continuous.TabulatedEnergyAngleDistribution": {"index": _up_to("NE")},
    "ACEtk.continuous.TabulatedAngleEnergyDistribution": {"index": _up_to("number_cosines")},
    "ACEtk.continuous.MultiDistributionData": {"index": _up_to("number_distributions")},
    "ACEtk.dosimetry.CrossSectionBlock": _DATA,
    "ACEtk.electroatomic.ElasticAngularDistributionBlock": {"index": _over("distributions")},
    "ACEtk.electroatomic.EnergyDistributionBlock": {"index": _over("distributions")},
    "ACEtk.electroatomic.SubshellTransitionDataBlock": _DATA,
    "ACEtk.electroatomic.PrincipalCrossSectionBlock": {"index": _up_to("NSSH")},
    "ACEtk.electroatomic.ElectronShellBlock": {"index": _up_to("NSH")},
    "ACEtk.electroatomic.ElectronSubshellBlock": {"index": _up_to("NSSH")},
    "ACEtk.photoatomic.ComptonProfileBlock": _DATA,
    "ACEtk.photoatomic.PhotoelectricCrossSectionBlock": {"index": _up_to("NSSH")},
    "ACEtk.thermal.ElasticAngularDistributionBlock": {"index": _up_to("NE")},
    "ACEtk.thermal.InelasticAngularDistributionBlock": {
        "index": _up_to("NE"), "incident": _up_to("NE"), "outgoing": _outgoing_after_incident},
}
