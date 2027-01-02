package com.autonomouslogic.everef.cli.structures;

import com.autonomouslogic.everef.http.EsiLimitExceededInterceptor;
import com.autonomouslogic.everef.openapi.esi.invoker.ApiResponse;
import java.time.Duration;
import java.time.Instant;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.Optional;
import javax.inject.Inject;
import javax.inject.Singleton;
import lombok.NonNull;
import lombok.SneakyThrows;
import lombok.extern.log4j.Log4j2;
import okhttp3.Response;

@Singleton
@Log4j2
public class StructureScrapeHelper {
	/**
	 * Remaining ESI error count at which the scrape waits for the error limit to reset.
	 * Leaves the rest of the limit for other scrapes on the same IP address.
	 */
	static final int ERROR_LIMIT_PAUSE_THRESHOLD = 25;

	@Inject
	protected StructureScrapeHelper() {}

	public Optional<Instant> getLastModified(ApiResponse<?> response) {
		return Optional.ofNullable(response.getHeaders().get("last-modified")).stream()
				.flatMap(l -> l.stream())
				.findFirst()
				.map(t -> ZonedDateTime.parse(t, DateTimeFormatter.RFC_1123_DATE_TIME)
						.toInstant());
	}

	public Optional<Instant> getLastModified(Response response) {
		return Optional.ofNullable(response.header("last-modified"))
				.map(t -> ZonedDateTime.parse(t, DateTimeFormatter.RFC_1123_DATE_TIME)
						.toInstant());
	}

	@SneakyThrows
	public void pauseIfErrorLimitLow(@NonNull Response response) {
		var pause = errorLimitPause(response);
		if (pause.isPresent()) {
			log.info("ESI error limit is low, waiting {} for it to reset", pause.get());
			Thread.sleep(pause.get().toMillis());
		}
	}

	/**
	 * Returns how long to wait after an error response when the ESI error limit is nearly used up.
	 */
	Optional<Duration> errorLimitPause(@NonNull Response response) {
		if (response.code() < 400) {
			return Optional.empty();
		}
		var remain = Optional.ofNullable(response.header(EsiLimitExceededInterceptor.ERROR_LIMIT_REMAIN_HEADER))
				.map(Integer::parseInt);
		var reset = Optional.ofNullable(response.header(EsiLimitExceededInterceptor.RESET_TIME_HEADER))
				.map(EsiLimitExceededInterceptor::parseResetTime);
		if (remain.isEmpty() || reset.isEmpty() || remain.get() > ERROR_LIMIT_PAUSE_THRESHOLD) {
			return Optional.empty();
		}
		return Optional.of(reset.get().plusSeconds(1));
	}
}
