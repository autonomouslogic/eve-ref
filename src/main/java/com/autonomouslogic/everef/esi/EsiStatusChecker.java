package com.autonomouslogic.everef.esi;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import javax.inject.Inject;
import javax.inject.Singleton;
import lombok.SneakyThrows;
import lombok.extern.log4j.Log4j2;
import org.apache.commons.lang3.exception.ExceptionUtils;
import tools.jackson.databind.json.JsonMapper;

@Singleton
@Log4j2
public class EsiStatusChecker {
	private static final List<String> PUBLIC_CONTRACTS_ROUTES = List.of(
			"/contracts/public/{region_id}",
			"/contracts/public/items/{contract_id}",
			"/contracts/public/bids/{contract_id}");
	private static final Set<String> USABLE_STATUSES = Set.of("OK", "Degraded");

	@Inject
	protected EsiHelper esiHelper;

	@Inject
	protected JsonMapper jsonMapper;

	@Inject
	protected EsiStatusChecker() {}

	/**
	 * Returns true if all the public contracts routes are usable.
	 * Returns false if any route is down, or if the status can't be read.
	 * @return
	 */
	public boolean publicContractsAvailable() {
		try {
			var statuses = fetchRouteStatuses();
			return PUBLIC_CONTRACTS_ROUTES.stream().allMatch(route -> USABLE_STATUSES.contains(statuses.get(route)));
		} catch (Exception e) {
			log.warn("Failed reading ESI status: {}", ExceptionUtils.getMessage(e));
			return false;
		}
	}

	@SneakyThrows
	private Map<String, String> fetchRouteStatuses() {
		var url = EsiUrl.modern().urlPath("/meta/status").build();
		try (var response = esiHelper.fetch(url)) {
			if (response.code() != 200) {
				throw new RuntimeException(String.format("Status endpoint returned %s", response.code()));
			}
			var routes = jsonMapper.readTree(response.body().string()).get("routes");
			var statuses = new HashMap<String, String>();
			routes.forEach(route -> statuses.put(
					route.get("path").textValue(), route.get("status").textValue()));
			return statuses;
		}
	}
}
