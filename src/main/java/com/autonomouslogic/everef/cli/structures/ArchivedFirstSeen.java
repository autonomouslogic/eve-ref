package com.autonomouslogic.everef.cli.structures;

import java.io.InputStream;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.stream.Collectors;
import java.util.zip.GZIPInputStream;
import javax.inject.Inject;
import lombok.SneakyThrows;
import tools.jackson.databind.json.JsonMapper;

/**
 * One-off source of the earliest archived first_seen per structure, from the 2026 scrape resets.
 * Remove together with the bundled resource once the restored values are confirmed.
 */
public class ArchivedFirstSeen {
	static final String RESOURCE = "/structures/first-seen-restore.json.gz";

	@Inject
	protected JsonMapper jsonMapper;

	@Inject
	protected ArchivedFirstSeen() {}

	@SneakyThrows
	public Map<Long, Instant> load() {
		try (InputStream in = new GZIPInputStream(ArchivedFirstSeen.class.getResourceAsStream(RESOURCE))) {
			var type = jsonMapper.getTypeFactory().constructMapType(LinkedHashMap.class, String.class, String.class);
			Map<String, String> raw = jsonMapper.readValue(in, type);
			return raw.entrySet().stream()
					.collect(Collectors.toMap(
							entry -> Long.parseLong(entry.getKey()), entry -> Instant.parse(entry.getValue())));
		}
	}
}
