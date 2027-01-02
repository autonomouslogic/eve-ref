package com.autonomouslogic.everef.cli.structures;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;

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
	void shouldAddUnknownArchivedStructureWithBooleansReset() {
		var archived = structure("Archived", "2020-01-01T00:00:00Z").put(ScrapeStructures.IS_PUBLIC_STRUCTURE, true);
		structureStore.restoreArchived(ID, archived);
		assertEquals(archived, store.get(ID));
		assertFalse(store.get(ID).get(ScrapeStructures.IS_PUBLIC_STRUCTURE).asBoolean());
	}

	@Test
	void shouldKeepStoredFieldsAndEarliestFirstSeen() {
		store.put(ID, structure("Stored", "2026-12-10T18:41:07Z"));
		structureStore.restoreArchived(ID, structure("Archived", "2016-11-17T00:00:00Z"));
		var node = store.get(ID);
		assertEquals("Stored", node.get("name").asText());
		assertEquals(
				"2016-11-17T00:00:00Z", node.get(ScrapeStructures.FIRST_SEEN).asText());
	}

	@Test
	void shouldMergeLatestOtherTimestamps() {
		var older = structure("Older", "2016-11-17T00:00:00Z")
				.put(ScrapeStructures.LAST_SEEN_PUBLIC_STRUCTURE, "2020-01-01T00:00:00Z");
		var newer = structure("Newer", "2017-01-01T00:00:00Z")
				.put(ScrapeStructures.LAST_SEEN_PUBLIC_STRUCTURE, "2019-01-01T00:00:00Z");
		var merged = StructureStore.mergeVersions(older, newer);
		assertEquals("Newer", merged.get("name").asText());
		assertEquals(
				"2016-11-17T00:00:00Z", merged.get(ScrapeStructures.FIRST_SEEN).asText());
		assertEquals(
				"2020-01-01T00:00:00Z",
				merged.get(ScrapeStructures.LAST_SEEN_PUBLIC_STRUCTURE).asText());
	}

	private ObjectNode structure(String name, String firstSeen) {
		return jsonMapper
				.createObjectNode()
				.put(ScrapeStructures.STRUCTURE_ID, ID)
				.put("name", name)
				.put(ScrapeStructures.FIRST_SEEN, firstSeen);
	}
}
