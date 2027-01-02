package com.autonomouslogic.everef.cli.structures;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;

import java.time.Instant;
import java.util.HashMap;
import java.util.Map;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

public class StructureStoreTest {
	private static final long ID = 1000000000001L;

	private final JsonMapper jsonMapper = new JsonMapper();
	private StructureStore structureStore;
	private Map<Long, JsonNode> store;

	@BeforeEach
	void before() {
		structureStore = new StructureStore();
		store = new HashMap<>();
		structureStore.setStore(store);
	}

	@Test
	void shouldReplaceLaterFirstSeen() {
		putStructure("2026-12-10T18:41:07Z");
		structureStore.restoreFirstSeen(ID, Instant.parse("2016-11-17T00:00:00Z"));
		assertEquals("2016-11-17T00:00:00Z", firstSeen());
	}

	@Test
	void shouldKeepEarlierFirstSeen() {
		putStructure("2015-01-01T00:00:00Z");
		structureStore.restoreFirstSeen(ID, Instant.parse("2016-11-17T00:00:00Z"));
		assertEquals("2015-01-01T00:00:00Z", firstSeen());
	}

	@Test
	void shouldSetMissingFirstSeen() {
		putStructure(null);
		structureStore.restoreFirstSeen(ID, Instant.parse("2016-11-17T00:00:00Z"));
		assertEquals("2016-11-17T00:00:00Z", firstSeen());
	}

	@Test
	void shouldNotAddUnknownStructures() {
		structureStore.restoreFirstSeen(ID, Instant.parse("2016-11-17T00:00:00Z"));
		assertFalse(store.containsKey(ID));
	}

	private void putStructure(String firstSeen) {
		ObjectNode node = jsonMapper.createObjectNode().put(ScrapeStructures.STRUCTURE_ID, ID);
		if (firstSeen != null) {
			node.put(ScrapeStructures.FIRST_SEEN, firstSeen);
		}
		store.put(ID, node);
	}

	private String firstSeen() {
		return store.get(ID).get(ScrapeStructures.FIRST_SEEN).asText();
	}
}
