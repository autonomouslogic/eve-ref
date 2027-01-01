package com.autonomouslogic.everef.cli.refdata.post;

import com.autonomouslogic.everef.refdata.DogmaAttribute;
import io.reactivex.rxjava3.core.Completable;
import java.util.List;
import java.util.Map;
import javax.inject.Inject;
import lombok.extern.log4j.Log4j2;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/**
 * Some dogma attributes have no unit referenced on them, although their meaning is known.
 * This decorator sets the units on those attributes.
 */
@Log4j2
public class MissingDogmaUnitsDecorator extends PostDecorator {
	private static final Map<Integer, List<Long>> attributeIdsByUnit = Map.of(
			// Length (m)
			1, List.of(162L, 157L, 247L, 257L, 416L, 655L, 937L, 938L, 941L, 950L, 954L, 1337L, 2046L, 2047L, 2786L),
			// Milliseconds
			101,
					List.of(
							475L, 476L, 630L, 636L, 869L, 943L, 945L, 1162L, 1579L, 1658L, 1659L, 1661L, 1672L, 1677L,
							1679L, 1681L, 2009L),
			// Modifier percent
			109, List.of(2600L, 2601L, 2602L, 2721L),
			// Real percent
			121, List.of(1849L),
			// Light year
			126, List.of(3097L),
			// Absolute percent
			127,
					List.of(
							497L, 504L, 638L, 639L, 640L, 723L, 725L, 930L, 931L, 932L, 933L, 1006L, 1007L, 1008L,
							1009L, 1010L, 1011L),
			// Money
			133, List.of(481L),
			// Boolean
			137,
					List.of(
							589L, 849L, 872L, 903L, 906L, 907L, 911L, 981L, 982L, 998L, 1033L, 1047L, 1048L, 1075L,
							1163L, 1330L, 1331L, 1414L, 1648L, 1649L, 1650L, 1652L, 1654L, 1852L, 1891L, 2019L, 2102L,
							2212L, 2213L, 2214L, 2450L, 2696L, 2740L, 2741L, 2742L, 3025L, 3038L, 3102L, 3125L, 3126L,
							3236L, 3265L, 3319L, 3320L, 3322L, 3324L, 3325L, 5599L, 5682L, 6108L),
			// Warp speed
			144, List.of(1950L),
			// Modifier real percent
			205, List.of(1821L, 2722L, 3260L));

	@Inject
	protected JsonMapper jsonMapper;

	private Map<Long, JsonNode> dogmaAttributes;

	@Inject
	protected MissingDogmaUnitsDecorator() {}

	public Completable create() {
		return Completable.fromAction(() -> {
			log.info("Decorating missing dogma units");
			dogmaAttributes = storeHandler.getRefStore("dogmaAttributes");
			attributeIdsByUnit.forEach(this::populateUnits);
		});
	}

	private void populateUnits(int unitId, List<Long> attributeIds) {
		attributeIds.forEach(attributeId -> populateUnit(attributeId, unitId));
	}

	private void populateUnit(long attributeId, int unitId) {
		var json = (ObjectNode) dogmaAttributes.get(attributeId);
		if (json == null) {
			log.warn("Missing dogma attribute [{}], skipping unit [{}]", attributeId, unitId);
			return;
		}
		var attr = jsonMapper.convertValue(json, DogmaAttribute.class);
		if (attr.getUnitId() != null) {
			if (attr.getUnitId() == unitId) {
				log.debug(
						"Redundant attempt to add missing unit on dogma attribute [{}], already present", attributeId);
				return;
			}
			log.warn(
					"Attempting to add missing unit [{}] to dogma attribute [{}], but unit is already present: [{}]",
					unitId,
					attributeId,
					attr.getUnitId());
		}
		json.put("unit_id", unitId);
		dogmaAttributes.put(attributeId, json);
	}
}
