package com.autonomouslogic.everef.cli;

import com.autonomouslogic.everef.util.archive.ArchivePathFactories;
import java.time.ZoneOffset;
import java.time.ZonedDateTime;
import java.time.temporal.ChronoUnit;
import javax.inject.Inject;
import lombok.extern.log4j.Log4j2;

/**
 * Scrapes system statistics from the ESI API.
 */
@Log4j2
public class ScrapeSystemStats implements Command {
	@Inject
	protected GenericHistoryScraper genericHistoryScraper;

	@Inject
	protected ScrapeSystemStats() {}

	@Override
	public void run() {
		var scrapeTime = ZonedDateTime.now(ZoneOffset.UTC).truncatedTo(ChronoUnit.SECONDS);
		log.info("Starting system stats scrape");

		genericHistoryScraper.fetchEsiAndUpload(
				"/universe/system_jumps/", ArchivePathFactories.SYSTEM_JUMPS, scrapeTime);
		genericHistoryScraper.fetchEsiAndUpload(
				"/universe/system_kills/", ArchivePathFactories.SYSTEM_KILLS, scrapeTime);

		log.info("Completed system stats scrape");
	}
}
