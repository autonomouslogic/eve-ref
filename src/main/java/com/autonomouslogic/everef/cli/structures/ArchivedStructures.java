package com.autonomouslogic.everef.cli.structures;

import com.autonomouslogic.everef.config.Configs;
import com.autonomouslogic.everef.http.OkHttpWrapper;
import com.autonomouslogic.everef.util.CompressUtil;
import com.autonomouslogic.everef.util.TempFiles;
import java.io.File;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.stream.Collectors;
import javax.inject.Inject;
import javax.inject.Named;
import lombok.SneakyThrows;
import lombok.extern.log4j.Log4j2;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/**
 * Loads the structures from the archive files before the 2026 scrape resets.
 * Remove with the restore step once the restored structures are confirmed.
 */
@Log4j2
public class ArchivedStructures {
	/**
	 * Oldest first, so that newer versions of a structure override older ones.
	 */
	static final List<String> FILES = List.of(
			"structures/history/2026/2026-05-20/structures-2026-05-20_12-41-07.v2.json.bz2",
			"structures/history/2026/2026-09-06/structures-2026-09-06_12-41-07.v2.json.bz2",
			"structures/history/2026/2026-09-10/structures-2026-09-10_06-41-08.v2.json.bz2",
			"structures/history/2026/2026-10-18/structures-2026-10-18_00-41-07.v2.json.bz2",
			"structures/history/2026/2026-10-23/structures-2026-10-23_18-41-08.v2.json.bz2",
			"structures/history/2026/2026-12-10/structures-2026-12-10_06-41-08.v2.json.bz2",
			"structures/history/2026/2026-12-10/structures-2026-12-10_12-41-08.v2.json.bz2");

	@Inject
	@Named("data")
	protected OkHttpWrapper okHttpWrapper;

	@Inject
	protected TempFiles tempFiles;

	@Inject
	protected JsonMapper jsonMapper;

	@Inject
	protected ArchivedStructures() {}

	/**
	 * Returns the newest version of each structure. Files missing from the archive are skipped.
	 */
	public Map<Long, ObjectNode> load() {
		var baseUrl = Configs.DATA_BASE_URL.getRequired();
		var structures = new HashMap<Long, ObjectNode>();
		for (var path : FILES) {
			addFile(structures, baseUrl + "/" + path);
		}
		log.info("Loaded {} archived structures", structures.size());
		return structures;
	}

	private void addFile(Map<Long, ObjectNode> structures, String url) {
		download(url)
				.ifPresent(file ->
						parse(file).forEach((id, node) -> structures.merge(id, node, StructureStore::mergeVersions)));
	}

	private Optional<File> download(String url) {
		var file = tempFiles.tempFile("structures-archive", ".json.bz2").toFile();
		try (var response = okHttpWrapper.download(url, file)) {
			if (response.code() == 404) {
				log.warn("Archived structures not found, skipping: {}", url);
				return Optional.empty();
			}
			if (response.code() != 200) {
				throw new IllegalStateException("Failed loading archived structures: HTTP " + response.code());
			}
			return Optional.of(file);
		}
	}

	@SneakyThrows
	private Map<Long, ObjectNode> parse(File file) {
		var type = jsonMapper.getTypeFactory().constructMapType(LinkedHashMap.class, String.class, ObjectNode.class);
		try (var in = CompressUtil.uncompress(file)) {
			Map<String, ObjectNode> raw = jsonMapper.readValue(in, type);
			return raw.entrySet().stream()
					.collect(Collectors.toMap(entry -> Long.parseLong(entry.getKey()), Map.Entry::getValue));
		}
	}
}
