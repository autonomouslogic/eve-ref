package com.autonomouslogic.everef.cli.refdata.post;

import static org.junit.jupiter.api.Assertions.assertEquals;

import com.autonomouslogic.everef.cli.refdata.StoreHandler;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

class MissingDogmaUnitsDecoratorTest {
	private record Case(long attributeId, Integer sdeUnitId, int unitId) {}

	private static final List<Case> CASES = List.of(
			new Case(162, null, 1),
			new Case(505, 3, 101),
			new Case(513, 3, 101),
			new Case(2794, 3, 101),
			new Case(2706, 3, 104),
			new Case(216, 105, 104),
			new Case(252, 109, 121),
			new Case(1453, 105, 127),
			new Case(1456, 105, 127),
			new Case(1459, 109, 127),
			new Case(1462, 109, 127),
			new Case(447, 105, 127),
			new Case(1671, 109, 205),
			new Case(1674, 109, 205),
			new Case(1675, 109, 205),
			new Case(1676, 109, 205),
			new Case(6557, 105, 111),
			new Case(2727, 9, 1),
			new Case(2534, 1, 114));

	private final JsonMapper jsonMapper = new JsonMapper();
	private final Map<Long, JsonNode> dogmaAttributes = new HashMap<>();
	private MissingDogmaUnitsDecorator decorator;

	@BeforeEach
	void before() {
		var storeHandler = Mockito.mock(StoreHandler.class);
		Mockito.when(storeHandler.getRefStore("dogmaAttributes")).thenReturn(dogmaAttributes);
		decorator = new MissingDogmaUnitsDecorator();
		decorator.jsonMapper = jsonMapper;
		decorator.setStoreHandler(storeHandler);
	}

	@Test
	void shouldSetExpectedUnitOnEveryOverride() {
		CASES.forEach(c -> putAttribute(c.attributeId(), c.sdeUnitId()));

		decorator.create().blockingAwait();

		CASES.forEach(c -> assertEquals(c.unitId(), unitId(c.attributeId())));
	}

	@Test
	void shouldKeepUnitsThatAreAlreadyCorrect() {
		CASES.forEach(c -> putAttribute(c.attributeId(), c.unitId()));

		decorator.create().blockingAwait();

		CASES.forEach(c -> assertEquals(c.unitId(), unitId(c.attributeId())));
	}

	private void putAttribute(long attributeId, Integer unitId) {
		ObjectNode json = jsonMapper.createObjectNode().put("attribute_id", attributeId);
		if (unitId != null) {
			json.put("unit_id", unitId);
		}
		dogmaAttributes.put(attributeId, json);
	}

	private int unitId(long attributeId) {
		return dogmaAttributes.get(attributeId).get("unit_id").asInt();
	}
}
