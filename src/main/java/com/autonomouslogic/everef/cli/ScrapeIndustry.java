package com.autonomouslogic.everef.cli;

import com.autonomouslogic.everef.util.archive.ArchivePathFactories;
import java.time.ZoneOffset;
import java.time.ZonedDateTime;
import java.time.temporal.ChronoUnit;
import javax.inject.Inject;
import lombok.extern.log4j.Log4j2;

/**
 * Scrapes industry-related data from the ESI API.
 */
@Log4j2
public class ScrapeIndustry implements Command {
	@Inject
	protected GenericHistoryScraper genericHistoryScraper;

	@Inject
	protected ScrapeIndustry() {}

	@Override
	public void run() {
		var scrapeTime = ZonedDateTime.now(ZoneOffset.UTC).truncatedTo(ChronoUnit.SECONDS);
		log.info("Starting industry scrape");

		genericHistoryScraper.fetchEsiAndUpload(
				"/industry/systems/", ArchivePathFactories.INDUSTRY_SYSTEMS, scrapeTime);
		genericHistoryScraper.fetchEsiAndUpload(
				"/industry/facilities/", ArchivePathFactories.INDUSTRY_FACILITIES, scrapeTime);

		log.info("Completed industry scrape");
	}
}
