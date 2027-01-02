package com.autonomouslogic.everef.cli.structures;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.autonomouslogic.everef.http.EsiLimitExceededInterceptor;
import java.time.Duration;
import java.util.Optional;
import okhttp3.Protocol;
import okhttp3.Request;
import okhttp3.Response;
import org.junit.jupiter.api.Test;

class StructureScrapeHelperTest {
	private final StructureScrapeHelper helper = new StructureScrapeHelper();

	@Test
	void shouldPauseUntilResetPlusOneSecondWhenErrorLimitIsAtThreshold() {
		var response = errorResponse(404, "25", "30");
		assertEquals(Optional.of(Duration.ofSeconds(31)), helper.errorLimitPause(response));
	}

	@Test
	void shouldPauseWhenErrorLimitIsBelowThreshold() {
		var response = errorResponse(420, "3", "12");
		assertEquals(Optional.of(Duration.ofSeconds(13)), helper.errorLimitPause(response));
	}

	@Test
	void shouldNotPauseWhenErrorLimitIsAboveThreshold() {
		var response = errorResponse(404, "26", "30");
		assertTrue(helper.errorLimitPause(response).isEmpty());
	}

	@Test
	void shouldNotPauseOnSuccess() {
		var response = errorResponse(200, "1", "30");
		assertTrue(helper.errorLimitPause(response).isEmpty());
	}

	@Test
	void shouldNotPauseWhenRemainHeaderIsMissing() {
		var response = response(404)
				.header(EsiLimitExceededInterceptor.RESET_TIME_HEADER, "30")
				.build();
		assertTrue(helper.errorLimitPause(response).isEmpty());
	}

	private Response errorResponse(int code, String remain, String reset) {
		return response(code)
				.header(EsiLimitExceededInterceptor.ERROR_LIMIT_REMAIN_HEADER, remain)
				.header(EsiLimitExceededInterceptor.RESET_TIME_HEADER, reset)
				.build();
	}

	private Response.Builder response(int code) {
		return new Response.Builder()
				.request(new Request.Builder()
						.url("https://esi.evetech.net/latest/")
						.build())
				.protocol(Protocol.HTTP_1_1)
				.code(code)
				.message("test");
	}
}
