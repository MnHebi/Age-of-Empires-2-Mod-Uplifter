"""Parameter roles for DAT effect commands.

Sourced from the published GenieTooling command reference
(`gokumodder/aoe2-genie-tooling`, MIT) and independently cross-checked
against the shipped 8.9 base DAT: for every type below, the claimed unit/tech
field was verified to hold values that resolve to plausibly-named units or
techs across all instances in the base data (`tools/probe_effect_matrix.py`).

Command parameters are `a`, `b`, `c` (int16) and `d` (float32). Roles:

* attribute modifiers (`0/4/5` and their team/enemy/neutral/Gaia and
  own-master-objects variants): ``a`` = unit, ``b`` = attribute, ``c`` =
  class, ``d`` = value.
* upgrade commands (`3/13/23/33/43/206`): ``a`` = source unit, ``b`` =
  destination unit.
* enable/disable (`2/12/22/32/42`): ``a`` = unit, ``b`` = mode.
* resource modifiers (`1/6` and variants): ``a`` = resource id.
* spawn unit (`7` and variants): ``a`` = unit.
* tech modifiers (`8/18/28/38/48`): ``a`` = tech.
* `101` tech cost modifier: ``a`` = tech, ``b`` = resource.
* `102` disable tech: ``d`` = the tech being disabled, ``a`` = a **unit**.
  This one is counter-intuitive and was corrected against the shipped data:
  the published reference calls ``a`` a tech id, but base 8.9 contains
  ``a = 1795`` (Dromon) alongside ``d = 903..911`` (Hulk/Carrack/Carvel Hull),
  and every other set ``a`` resolves to a unit (BDGAL, KIPCHAK, ELEITIS,
  SDGAL, BGCC). Remapping it as a tech would silently corrupt naval tech
  disables and several civilization bonuses.
* `103` tech time modifier: ``a`` = tech.

Types not listed carry no ID references we remap. ``255`` appears in real
data with only ``-1``/small scalars and is left unmapped deliberately.
"""

from __future__ import annotations

#: effect command type -> {parameter name: ID space}
COMMAND_REFS: dict[int, dict[str, str]] = {
    # --- base commands -------------------------------------------------
    0: {'a': 'unit'},                                    # attribute modifier (set)
    1: {'a': 'resource'},                                # resource modifier
    2: {'a': 'unit'},                                    # enable/disable unit
    3: {'a': 'unit', 'b': 'unit'},                       # upgrade unit
    4: {'a': 'unit'},                                    # attribute modifier (+/-)
    5: {'a': 'unit'},                                    # attribute modifier (*)
    6: {'a': 'resource'},                                # resource modifier (*)
    7: {'a': 'unit'},                                    # spawn unit
    8: {'a': 'tech'},                                    # modify tech
    # --- team variants -------------------------------------------------
    10: {'a': 'unit'},
    11: {'a': 'resource'},
    12: {'a': 'unit'},
    13: {'a': 'unit', 'b': 'unit'},
    14: {'a': 'unit'},
    15: {'a': 'unit'},
    16: {'a': 'resource'},
    17: {'a': 'unit'},
    18: {'a': 'tech'},
    # --- enemy variants ------------------------------------------------
    20: {'a': 'unit'},
    21: {'a': 'resource'},
    22: {'a': 'unit'},
    23: {'a': 'unit', 'b': 'unit'},
    24: {'a': 'unit'},
    25: {'a': 'unit'},
    26: {'a': 'resource'},
    27: {'a': 'unit'},
    28: {'a': 'tech'},
    # --- neutral variants ----------------------------------------------
    30: {'a': 'unit'},
    31: {'a': 'resource'},
    32: {'a': 'unit'},
    33: {'a': 'unit', 'b': 'unit'},
    34: {'a': 'unit'},
    35: {'a': 'unit'},
    36: {'a': 'resource'},
    37: {'a': 'unit'},
    38: {'a': 'tech'},
    # --- Gaia variants -------------------------------------------------
    40: {'a': 'unit'},
    41: {'a': 'resource'},
    42: {'a': 'unit'},
    43: {'a': 'unit', 'b': 'unit'},
    44: {'a': 'unit'},
    45: {'a': 'unit'},
    46: {'a': 'resource'},
    47: {'a': 'unit'},
    48: {'a': 'tech'},
    # --- DE-specific commands -----------------------------------------
    101: {'a': 'tech'},                      # tech cost modifier
    102: {'a': 'unit', 'd': 'tech'},         # disable tech (a = affected unit)
    103: {'a': 'tech'},                      # tech time modifier
    200: {'a': 'unit'},                      # own master objects attribute (set)
    201: {'a': 'unit'},                      # own master objects attribute (+/-)
    202: {'a': 'unit'},                      # own master objects attribute (*)
    203: {'a': 'unit'},                      # selected unit attribute (set)
    204: {'a': 'unit'},                      # selected unit attribute (+/-)
    205: {'a': 'unit'},                      # selected unit attribute (*)
    206: {'a': 'unit', 'b': 'unit'},         # transform selected unit
}

#: Types seen in shipped data but with no confirmed ID-carrying parameters.
UNMAPPED_TYPES: frozenset[int] = frozenset({255})

#: Resource IDs are referenced but resources are not an array we reorder.
RESOURCE_SPACE = 'resource'
