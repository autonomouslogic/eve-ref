package com.autonomouslogic.everef.cli;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;

import com.autonomouslogic.everef.http.EsiLimitExceededInterceptor;
import com.autonomouslogic.everef.s3.S3Util;
import com.autonomouslogic.everef.test.DaggerTestComponent;
import com.autonomouslogic.everef.test.TestDataUtil;
import com.autonomouslogic.everef.util.archive.ArchivePathFactories;
import java.time.ZoneOffset;
import java.time.ZonedDateTime;
import javax.inject.Inject;
import lombok.SneakyThrows;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junitpioneer.jupiter.SetEnvironmentVariable;

@SetEnvironmentVariable(key = "ESI_USER_AGENT", value = "user-agent")
@SetEnvironmentVariable(key = "ESI_RATE_LIMIT_PER_S", value = "100")
@SetEnvironmentVariable(key = "ESI_BASE_URL", value = "http://localhost:" + TestDataUtil.TEST_PORT)
@SetEnvironmentVariable(key = "DATA_PATH", value = "s3://data-bucket/base/")
@Timeout(30)
public class GenericHistoryScraperTest {
	private static final String SYSTEM_KILLS_PATH = "/latest/universe/system_kills/?datasource=tranquility";

	@Inject
	GenericHistoryScraper scraper;

	MockWebServer server;

	@BeforeEach
	@SneakyThrows
	void before() {
		DaggerTestComponent.builder().build().inject(this);
		scraper.s3Util = mock(S3Util.class);
		server = new MockWebServer();
		server.enqueue(
				new MockResponse().setResponseCode(420).setHeader(EsiLimitExceededInterceptor.RESET_TIME_HEADER, "1"));
		server.enqueue(new MockResponse().setResponseCode(200).setBody("[]"));
		server.start(TestDataUtil.TEST_PORT);
	}

	@AfterEach
	@SneakyThrows
	void after() {
		server.close();
	}

	@Test
	@SneakyThrows
	void shouldWaitForErrorLimitAndUploadWhenFetchingFromEsi() {
		scraper.fetchEsiAndUpload(
				"/universe/system_kills/", ArchivePathFactories.SYSTEM_KILLS, ZonedDateTime.now(ZoneOffset.UTC));

		assertEquals(SYSTEM_KILLS_PATH, server.takeRequest().getPath());
		assertEquals(SYSTEM_KILLS_PATH, server.takeRequest().getPath());
		verify(scraper.s3Util)
				.uploadLatestAndArchive(any(), any(), any(), any(), any(), anyString(), anyString(), any());
	}
}
