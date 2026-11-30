"""Versioned explanatory notices are trusted application text, not model output."""
from .verifier import CHECKER_VERSION

LEGACY_NOTICE = 'Machine support checks are not expert review. All claims require exact wording in every cited quotation; quantitative claims also require a safe source.'
GENERATED_NOTICE = 'Machine support checks are not expert review. Generated answers must be supported by every cited source; exact quotations remain available for checking. Quantitative claims also require exact wording and a safe source.'
FIXED_NOTICES = frozenset((LEGACY_NOTICE, GENERATED_NOTICE))


def policy_notice(checker_version):
    return GENERATED_NOTICE if checker_version == CHECKER_VERSION else LEGACY_NOTICE
