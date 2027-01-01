package com.autonomouslogic.everef.cli.refdata.post;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.mockito.Mockito.lenient;

import com.autonomouslogic.everef.cli.refdata.StoreHandler;
import com.autonomouslogic.everef.test.DaggerTestComponent;
import java.util.HashMap;
import java.util.Map;
import javax.inject.Inject;
import lombok.SneakyThrows;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

@ExtendWith(MockitoExtension.class)
public class MissingDogmaUnitsDecoratorTest {
	private static final long CAN_NOT_BE_TRAINED_ON_TRIAL = 1047;
	private static final long RADIUS = 162;
	private static final int BOOLEAN_UNIT = 137;

	@Mock
	StoreHandler storeHandler;

	@Inject
	MissingDogmaUnitsDecorator decorator;

	@Inject
	JsonMapper jsonMapper;

	Map<Long, JsonNode> dogmaAttributes;

	@BeforeEach
	@SneakyThrows
	void before() {
		DaggerTestComponent.builder().build().inject(this);

		dogmaAttributes = new HashMap<>();
		lenient().when(storeHandler.getRefStore("dogmaAttributes")).thenReturn(dogmaAttributes);
		decorator.setStoreHandler(storeHandler);
	}

	@Test
	@SneakyThrows
	void setsMissingUnit() {
		dogmaAttributes.put(CAN_NOT_BE_TRAINED_ON_TRIAL, attribute(CAN_NOT_BE_TRAINED_ON_TRIAL, null));

		decorator.create().blockingAwait();

		assertEquals(
				BOOLEAN_UNIT,
				dogmaAttributes.get(CAN_NOT_BE_TRAINED_ON_TRIAL).get("unit_id").asInt());
	}

	@Test
	@SneakyThrows
	void leavesCorrectUnitAlone() {
		dogmaAttributes.put(RADIUS, attribute(RADIUS, 1));

		decorator.create().blockingAwait();

		assertEquals(1, dogmaAttributes.get(RADIUS).get("unit_id").asInt());
	}

	@Test
	@SneakyThrows
	void skipsMissingAttribute() {
		decorator.create().blockingAwait();

		assertFalse(dogmaAttributes.containsKey(CAN_NOT_BE_TRAINED_ON_TRIAL));
	}

	private ObjectNode attribute(long attributeId, Integer unitId) {
		var node = jsonMapper.createObjectNode().put("attribute_id", attributeId);
		if (unitId != null) {
			node.put("unit_id", unitId);
		}
		return node;
	}
}
