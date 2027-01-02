package com.autonomouslogic.everef.cli;

import com.autonomouslogic.everef.util.archive.ArchivePathFactories;
import java.time.ZoneOffset;
import java.time.ZonedDateTime;
import java.time.temporal.ChronoUnit;
import javax.inject.Inject;
import lombok.extern.log4j.Log4j2;

/**
 * Scrapes sovereignty-related data from the ESI API.
 */
@Log4j2
public class ScrapeSovereignty implements Command {
	@Inject
	protected GenericHistoryScraper genericHistoryScraper;

	@Inject
	protected ScrapeSovereignty() {}

	@Override
	public void run() {
		var scrapeTime = ZonedDateTime.now(ZoneOffset.UTC).truncatedTo(ChronoUnit.SECONDS);
		log.info("Starting sovereignty scrape");

		genericHistoryScraper.fetchEsiAndUpload("/sovereignty/map/", ArchivePathFactories.SOVEREIGNTY_MAP, scrapeTime);
		genericHistoryScraper.fetchEsiAndUpload(
				"/sovereignty/structures/", ArchivePathFactories.SOVEREIGNTY_STRUCTURES, scrapeTime);
		genericHistoryScraper.fetchEsiAndUpload(
				"/sovereignty/campaigns/", ArchivePathFactories.SOVEREIGNTY_CAMPAIGNS, scrapeTime);

		log.info("Completed sovereignty scrape");
	}
}
