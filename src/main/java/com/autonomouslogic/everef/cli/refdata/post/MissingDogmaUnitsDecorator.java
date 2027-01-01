package com.autonomouslogic.everef.cli.refdata.post;

import com.autonomouslogic.everef.refdata.DogmaAttribute;
import io.reactivex.rxjava3.core.Completable;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import javax.inject.Inject;
import lombok.extern.log4j.Log4j2;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/**
 * Sets the unit on dogma attributes where the SDE has none, or the wrong one.
 * The SDE unit is stored with each override, so a change in the SDE is logged.
 */
@Log4j2
public class MissingDogmaUnitsDecorator extends PostDecorator {
	private static final List<UnitOverride> UNIT_OVERRIDES = List.of(
			// Radius -> meters
			new UnitOverride(162, null, 1),
			new UnitOverride(505, 3, 101), // warpScrambleDuration -> milliseconds
			new UnitOverride(513, 3, 101), // modifyTargetSpeedDuration -> milliseconds
			new UnitOverride(2794, 3, 101), // cynoJammerActivationDelay -> milliseconds
			new UnitOverride(2706, 3, 104), // moonAsteroidDecayTimeMultiplier -> multiplier
			new UnitOverride(216, 105, 104), // capacitorNeedMultiplier -> multiplier
			new UnitOverride(252, 109, 121), // entitySecurityStatusKillBonus -> real percent
			new UnitOverride(1453, 105, 127), // npcRemoteArmorRepairChance -> absolute percent
			new UnitOverride(1456, 105, 127), // npcRemoteArmorRepairThreshold -> absolute percent
			new UnitOverride(1459, 109, 127), // npcRemoteShieldBoostChance -> absolute percent
			new UnitOverride(1462, 109, 127), // npcRemoteShieldBoostThreshold -> absolute percent
			new UnitOverride(447, 105, 127), // smugglingChanceBonus -> absolute percent
			new UnitOverride(1671, 109, 205), // entityGroupShieldResistanceBonus -> modifier real percent
			new UnitOverride(1674, 109, 205), // entityGroupSpeedBonus -> modifier real percent
			new UnitOverride(1675, 109, 205), // entityGroupPropJamBonus -> modifier real percent
			new UnitOverride(1676, 109, 205), // entityGroupArmorResistanceBonus -> modifier real percent
			new UnitOverride(6557, 105, 111), // aberrant capacitor recharge rate -> inversed modifier percent
			new UnitOverride(2727, 9, 1), // asteroidMaxRadius -> meters
			new UnitOverride(2534, 1, 114)); // behaviorECMDischarge -> gigajoules

	@Inject
	protected JsonMapper jsonMapper;

	private Map<Long, JsonNode> dogmaAttributes;

	@Inject
	protected MissingDogmaUnitsDecorator() {}

	public Completable create() {
		return Completable.fromAction(() -> {
			log.info("Decorating dogma attribute units");
			dogmaAttributes = storeHandler.getRefStore("dogmaAttributes");
			UNIT_OVERRIDES.forEach(this::populateUnit);
		});
	}

	private void populateUnit(UnitOverride override) {
		var json = (ObjectNode) dogmaAttributes.get(override.attributeId());
		Objects.requireNonNull(json, "Missing dogma attribute: " + override.attributeId());
		var attr = jsonMapper.convertValue(json, DogmaAttribute.class);
		if (Objects.equals(attr.getUnitId(), override.unitId())) {
			log.debug("Dogma attribute [{}] already has unit [{}]", override.attributeId(), override.unitId());
			return;
		}
		if (!Objects.equals(attr.getUnitId(), override.sdeUnitId())) {
			log.warn(
					"Overriding unit on dogma attribute [{}]. SDE unit [{}] differs from expected [{}]",
					override.attributeId(),
					attr.getUnitId(),
					override.sdeUnitId());
		}
		json.put("unit_id", override.unitId());
		dogmaAttributes.put(override.attributeId(), json);
	}

	private record UnitOverride(long attributeId, Integer sdeUnitId, int unitId) {}
}
