package com.autonomouslogic.everef.cli.markethistory.scrape;

import com.autonomouslogic.commons.rxjava3.Rx3Util;
import com.autonomouslogic.everef.esi.EsiHelper;
import com.autonomouslogic.everef.esi.EsiUrl;
import com.autonomouslogic.everef.model.RegionTypePair;
import io.reactivex.rxjava3.core.Flowable;
import java.time.Duration;
import java.util.List;
import javax.inject.Inject;
import lombok.NonNull;
import lombok.Setter;
import lombok.extern.log4j.Log4j2;
import org.apache.commons.lang3.exception.ExceptionUtils;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

@Log4j2
class MarketHistoryFetcher {
	@Inject
	protected JsonMapper jsonMapper;

	@Inject
	protected EsiHelper esiHelper;

	@Setter
	@NonNull
	private MarketHistorySourceStats stats;

	@Inject
	protected MarketHistoryFetcher() {}

	public Flowable<JsonNode> fetchMarketHistory(RegionTypePair pair) {
		return Flowable.defer(() -> {
			var esiUrl = EsiUrl.builder()
					.urlPath(String.format("/markets/%s/history/?type_id=%s", pair.getRegionId(), pair.getTypeId()))
					.build();
			var r = esiHelper.fetch(esiUrl);
			return Flowable.just(r)
					.flatMapIterable(response -> esiHelper.filterResponsesByErrorStatus(List.of(response), esiUrl))
					.flatMap(response -> {
						int statusCode = response.code();
						if (statusCode == 200) {
							var arrayNodes = esiHelper.decodeArrayNode(esiUrl, esiHelper.decodeResponse(response));
							return Flowable.fromIterable(arrayNodes)
									.map(e -> esiHelper.populateLastModified(e, response))
									.doOnNext(e -> stats.hit(pair));
						} else {
							log.warn("Unknown status code {} for URL {}", statusCode, esiUrl);
							return Flowable.empty();
						}
					})
					.doOnNext(node -> ((ObjectNode) node)
							.put("region_id", pair.getRegionId())
							.put("type_id", pair.getTypeId()))
					.compose(Rx3Util.retryWithDelayFlowable(2, Duration.ofSeconds(10), e -> {
						log.warn("Retrying {} due to {}", esiUrl, ExceptionUtils.getRootCauseMessage(e));
						return true;
					}))
					.doFinally(() -> r.close());
		});
	}
}
