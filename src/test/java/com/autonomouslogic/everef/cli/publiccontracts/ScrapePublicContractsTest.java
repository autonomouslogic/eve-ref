package com.autonomouslogic.everef.cli.publiccontracts;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.lenient;

import com.autonomouslogic.commons.concurrent.VirtualThreads;
import com.autonomouslogic.everef.cli.CommandSkippedException;
import com.autonomouslogic.everef.esi.LocationPopulator;
import com.autonomouslogic.everef.esi.MockLocationPopulatorModule;
import com.autonomouslogic.everef.test.DaggerTestComponent;
import com.autonomouslogic.everef.test.MockS3Adapter;
import com.autonomouslogic.everef.test.TestDataUtil;
import com.autonomouslogic.everef.url.S3Url;
import com.autonomouslogic.everef.util.DataIndexHelper;
import io.sentry.Hint;
import io.sentry.Sentry;
import io.sentry.SentryEvent;
import io.sentry.SentryLevel;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.ZonedDateTime;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Supplier;
import java.util.stream.Collectors;
import javax.inject.Inject;
import javax.inject.Named;
import lombok.SneakyThrows;
import lombok.extern.log4j.Log4j2;
import okhttp3.mockwebserver.Dispatcher;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;
import okio.Buffer;
import org.jetbrains.annotations.NotNull;
import org.jetbrains.annotations.Nullable;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Disabled;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.junitpioneer.jupiter.SetEnvironmentVariable;
import org.mockito.Mock;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;
import software.amazon.awssdk.services.s3.S3AsyncClient;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/**
 * End-to-end tests for {@link ScrapePublicContracts}. Each test method is self-contained: it sets
 * up the ESI mock, runs the scrape, and asserts the resulting archive and ESI calls.
 */
@ExtendWith(MockitoExtension.class)
@Timeout(30)
@Log4j2
@SetEnvironmentVariable(key = "DATA_PATH", value = "s3://" + ScrapePublicContractsTest.BUCKET_NAME + "/base/")
@SetEnvironmentVariable(key = "DATA_BASE_URL", value = "http://localhost:" + TestDataUtil.TEST_PORT)
@SetEnvironmentVariable(key = "ESI_USER_AGENT", value = "user-agent")
@SetEnvironmentVariable(key = "ESI_BASE_URL", value = "http://localhost:" + TestDataUtil.TEST_PORT)
@SetEnvironmentVariable(key = "REF_DATA_BASE_URL", value = "http://localhost:" + TestDataUtil.TEST_PORT)
public class ScrapePublicContractsTest {
	static final String BUCKET_NAME = "data-bucket";

	/** Minimal meta-group 15 (Abyssal) response with no type IDs, sufficient for non-abyssal item tests. */
	private static final String NON_ABYSSAL_META_GROUPS_JSON = """
		{"meta_group_id":15,"type_ids":[]}""";

	private static final String ARCHIVE_FILE =
			"base/public-contracts/history/2020/2020-02-03/public-contracts-2020-02-03_04-05-06.v2.tar.bz2";
	private static final String LATEST_FILE = "base/public-contracts/public-contracts-latest.v2.tar.bz2";
	private static final String STATUS_PATH = "/meta/status";
	private static final String REGION_ROUTE = "/contracts/public/{region_id}";
	private static final String ITEMS_ROUTE = "/contracts/public/items/{contract_id}";
	private static final String BIDS_ROUTE = "/contracts/public/bids/{contract_id}";

	@Inject
	ScrapePublicContracts scrapePublicContracts;

	@Inject
	ContractAbyssalFetcher abyssalFetcher;

	@Inject
	@Named("data")
	S3AsyncClient dataClient;

	@Inject
	MockS3Adapter mockS3Adapter;

	@Inject
	TestDataUtil testDataUtil;

	@Inject
	DataIndexHelper dataIndexHelper;

	@Inject
	JsonMapper objectMapper;

	@Mock
	LocationPopulator locationPopulator;

	final String lastModified = "Mon, 03 Apr 2023 03:47:30 GMT";
	final Instant lastModifiedInstant = Instant.parse("2023-04-03T03:47:30Z");

	AtomicReference<SentryEvent> sentryEvent;

	MockWebServer server;

	private Map<String, List<Map<String, String>>> records;
	private List<String> requestPaths;
	private byte[] content;

	@BeforeEach
	@SneakyThrows
	void before() {
		DaggerTestComponent.builder()
				.mockLocationPopulatorModule(new MockLocationPopulatorModule().setLocationPopulator(locationPopulator))
				.build()
				.inject(this);
		lenient().when(locationPopulator.populate(any(), any())).thenAnswer(MockLocationPopulatorModule.mockPopulate());

		sentryEvent = new AtomicReference<SentryEvent>();
		Sentry.init(options -> {
			options.setEnableExternalConfiguration(true);
			options.setDsn("https://abc@abc.ingest.us.sentry.io/123");
			options.setBeforeSend((@Nullable SentryEvent event, @NotNull Hint hint) -> {
				sentryEvent.set(event);
				return null;
			});
		});
		assertTrue(Sentry.isEnabled());

		server = new MockWebServer();
		server.start(TestDataUtil.TEST_PORT);
	}

	@AfterEach
	@SneakyThrows
	void after() {
		server.close();
	}

	// ############ Contracts

	/**
	 * No previous archive on S3. A single courier contract in one region. Courier contracts have no
	 * items or bids, so only contracts.csv should have data.
	 */
	@Test
	@SneakyThrows
	void singleCourierContractNoExistingArchive() {
		var contracts = List.of(contract(100));
		server.setDispatcher(dispatcher().withRegion(10000001).withContracts(10000001, contractsJson(contracts)));
		run();
		assertEquals(expectedContracts(contracts, 10000001), records.get("contracts.csv"));
		assertNoSubData();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	/**
	 * No previous archive on S3. Two courier contracts in one region, one page. Both should appear
	 * in the archive with no items or bids.
	 */
	@Test
	@SneakyThrows
	void twoCourierContractsNoExistingArchive() {
		var contracts = List.of(contract(200), contract(201));
		server.setDispatcher(dispatcher().withRegion(10000001).withContracts(10000001, contractsJson(contracts)));
		run();
		assertEquals(expectedContracts(contracts, 10000001), records.get("contracts.csv"));
		assertNoSubData();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	/**
	 * No previous archive on S3. One contract on each of two pages for the same region. Both should
	 * appear in the archive, verifying that pagination fetches all pages.
	 */
	@Test
	@SneakyThrows
	void paginatedCourierContractsNoExistingArchive() {
		var page1 = List.of(contract(300));
		var page2 = List.of(contract(301));
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, 1, contractsJson(page1))
				.withContracts(10000001, 2, contractsJson(page2)));
		run();
		var allContracts = new ArrayList<>(page1);
		allContracts.addAll(page2);
		assertEquals(expectedContracts(allContracts, 10000001), records.get("contracts.csv"));
		assertNoSubData();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=2",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	/**
	 * No previous archive on S3. One contract in each of two regions. Both should appear in the
	 * archive, verifying that all regions are scraped.
	 */
	@Test
	@SneakyThrows
	void contractsInTwoRegionsNoExistingArchive() {
		var region1Contracts = List.of(contract(400));
		var region2Contracts = List.of(contract(401));
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withRegion(10000002)
				.withContracts(10000001, contractsJson(region1Contracts))
				.withContracts(10000002, contractsJson(region2Contracts)));
		run();
		assertEquals(
				sortedByContractId(
						expectedContracts(region1Contracts, 10000001), expectedContracts(region2Contracts, 10000002)),
				records.get("contracts.csv"));
		assertNoSubData();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/10000002?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/10000002/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	/**
	 * An existing archive contains a courier contract. The same contract is returned by the ESI.
	 * The contract should still be in the new archive, but http_last_modified should be updated.
	 */
	@Test
	@SneakyThrows
	void existingCourierContractUpdates() {
		var contract = contract(500);
		var oldLastModifiedInstant = Instant.parse("2023-03-01T00:00:00Z");

		var existingContracts = expectedContracts(List.of(contract), 10000001);
		existingContracts.forEach(m -> m.put("http_last_modified", oldLastModifiedInstant.toString()));
		var existingArchive = createExistingArchive(existingContracts);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withLatestArchive(existingArchive));
		run();
		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertNoSubData();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	/**
	 * An existing archive has two courier contracts. The ESI returns only one of them. The new archive
	 * should contain only the contract returned by the ESI; the other should be dropped.
	 */
	@Test
	@SneakyThrows
	void missingContractRemovedFromArchive() {
		var kept = contract(600);
		var dropped = contract(601);

		var existingContracts = expectedContracts(List.of(kept, dropped), 10000001);
		var existingArchive = createExistingArchive(existingContracts);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(kept)))
				.withLatestArchive(existingArchive));
		run();

		assertEquals(expectedContracts(List.of(kept), 10000001), records.get("contracts.csv"));
		assertNoSubData();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	// ############ Items

	/**
	 * No previous archive. One non-abyssal item on a single contract. Both item_exchange and
	 * auction contracts fetch items.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void singleItemNoExistingArchive(String contractType) {
		var item = item(700001, 34);
		var contract = contract(700).put("type", contractType);
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(700, itemsJson(List.of(item)))
				.withMetaGroups(NON_ABYSSAL_META_GROUPS_JSON));
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(700, List.of(item)), records.get("contract_items.csv"));
		assertNoSubDataExceptItems();
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/700?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/700?datasource=tranquility&language=en&page=1",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/700?datasource=tranquility&language=en&page=1",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		}
		assertDataIndex();
	}

	/**
	 * No previous archive. Two items on two separate pages for a single contract. Both pages should
	 * be fetched and both items should appear in the archive.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void paginatedItemsNoExistingArchive(String contractType) {
		var item1 = item(800001, 34);
		var item2 = item(800002, 35);
		var contract = contract(800).put("type", contractType);
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(800, 1, itemsJson(List.of(item1)))
				.withItems(800, 2, itemsJson(List.of(item2)))
				.withMetaGroups(NON_ABYSSAL_META_GROUPS_JSON));
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(800, List.of(item1, item2)), records.get("contract_items.csv"));
		assertNoSubDataExceptItems();
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/800?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/800?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/800?datasource=tranquility&language=en&page=2",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/800?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/800?datasource=tranquility&language=en&page=2",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		}
		assertDataIndex();
	}

	/**
	 * Existing archive has two contracts (item_exchange or auction), each with items. The ESI only
	 * returns one of them. The missing contract should be removed from the new archive along with its
	 * items.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void missingContractItemsRemovedFromArchive(String contractType) {
		var itemA = item(1000001, 34);
		var itemB = item(1001001, 35);
		var contractA = contract(1000).put("type", contractType);
		var contractB = contract(1001).put("type", contractType);

		var existingContracts = sortedByContractId(
				expectedContracts(List.of(contractA), 10000001), expectedContracts(List.of(contractB), 10000001));
		var existingItems = sortedByRecordId(expectedItems(1000, List.of(itemA)), expectedItems(1001, List.of(itemB)));
		var existingArchive = createExistingArchive(existingContracts, existingItems);

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contractA)))
				.withLatestArchive(existingArchive);
		if ("auction".equals(contractType)) {
			d.withBids(1000, bidsJson(List.of()));
		}
		server.setDispatcher(d);
		run();

		assertEquals(expectedContracts(List.of(contractA), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(1000, List.of(itemA)), records.get("contract_items.csv"));
		if ("auction".equals(contractType)) {
			assertEquals(List.of(), records.get("contract_bids.csv"));
			assertNoSubDataExceptItemsAndBids();
			assertLatestFileMatches();
			assertRequestPaths(
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/1000?datasource=tranquility&language=en&page=1",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		} else {
			assertNoSubDataExceptItems();
			assertLatestFileMatches();
			assertRequestPaths(
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		}
		assertDataIndex();
	}
	/**
	 * Existing archive has an item_exchange contract with items. The ESI returns that same contract
	 * plus a new item_exchange contract. Items for the existing contract should not be re-fetched;
	 * items for the new contract should be fetched.
	 */
	@Test
	@SneakyThrows
	void existingItemExchangeItemsNotRefetched() {
		var itemA = item(1100001, 34);
		var itemC = item(1102001, 36);
		var contractA = contract(1100).put("type", "item_exchange");
		var contractC = contract(1102).put("type", "item_exchange");

		var existingContracts = expectedContracts(List.of(contractA), 10000001);
		var existingItems = expectedItems(1100, List.of(itemA));
		var existingArchive = createExistingArchive(existingContracts, existingItems);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contractA, contractC)))
				.withItems(1102, itemsJson(List.of(itemC)))
				.withLatestArchive(existingArchive)
				.withMetaGroups(NON_ABYSSAL_META_GROUPS_JSON));
		run();

		assertEquals(
				sortedByContractId(
						expectedContracts(List.of(contractA), 10000001),
						expectedContracts(List.of(contractC), 10000001)),
				records.get("contracts.csv"));
		assertEquals(
				sortedByRecordId(expectedItems(1100, List.of(itemA)), expectedItems(1102, List.of(itemC))),
				records.get("contract_items.csv"));
		assertNoSubDataExceptItems();
		assertLatestFileMatches();
		assertRequestPaths(
				"/groups/1964",
				"/groups/4820",
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/items/1102?datasource=tranquility&language=en&page=1",
				"/meta_groups/15",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}
	/**
	 * No previous archive. Contract items endpoint returns 404. The contract should appear in the
	 * archive with no items saved for it.
	 */
	@Disabled // @TODO causes a timeout
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void contractItems404ResultsInNoItemsSaved(String contractType) {
		var contract = contract(2100).put("type", contractType);
		server.setDispatcher(
				dispatcher().withRegion(10000001).withContracts(10000001, contractsJson(List.of(contract))));
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(List.of(), records.get("contract_items.csv"));
		assertNoSubDataExceptItems();
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/2100?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/2100?datasource=tranquility&language=en&page=1",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/2100?datasource=tranquility&language=en&page=1",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		}
		assertDataIndex();
	}

	/**
	 * Existing archive has a contract with no items. The ESI returns the same contract. Items should
	 * be re-fetched since the archive has no items for that contract.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void missingItemsInArchiveRetried(String contractType) {
		var item = item(2200001, 34);
		var contract = contract(2200).put("type", contractType);

		var existingContracts = expectedContracts(List.of(contract), 10000001);
		var existingArchive = createExistingArchive(existingContracts);

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(2200, itemsJson(List.of(item)))
				.withLatestArchive(existingArchive)
				.withMetaGroups(NON_ABYSSAL_META_GROUPS_JSON);
		if ("auction".equals(contractType)) {
			d.withBids(2200, bidsJson(List.of()));
		}
		server.setDispatcher(d);
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(2200, List.of(item)), records.get("contract_items.csv"));
		assertNoSubDataExceptItems();
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/2200?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/2200?datasource=tranquility&language=en&page=1",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/2200?datasource=tranquility&language=en&page=1",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		}
		assertDataIndex();
	}

	/**
	 * Existing archive has a non-abyssal item but no corresponding contract record (the contract was
	 * never in the archive). The contract is also absent from ESI. The dangling item must be cleared
	 * from the new snapshot.
	 */
	@Test
	@SneakyThrows
	void danglingItemWithNoContractIsCleared() {
		var item = item(2900001, 34);
		var danglingItems = expectedItems(2900, List.of(item));
		var existingArchive = createExistingArchive(List.of(), danglingItems);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of()))
				.withLatestArchive(existingArchive));
		run();

		assertEquals(List.of(), records.get("contracts.csv"));
		assertNoSubData();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	// ############ Bids

	/**
	 * No previous archive. Single auction contract with one bid. Both the contract and the bid
	 * should appear in the archive.
	 */
	@Test
	@SneakyThrows
	void singleBidNoExistingArchive() {
		var bid = bid(900001);
		var contract = contract(900).put("type", "auction");
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(900, itemsJson(List.of()))
				.withBids(900, bidsJson(List.of(bid)))
				.withMetaGroups(NON_ABYSSAL_META_GROUPS_JSON));
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(List.of(), records.get("contract_items.csv"));
		assertEquals(expectedBids(900, List.of(bid)), records.get("contract_bids.csv"));
		assertNoSubDataExceptItemsAndBids();
		assertLatestFileMatches();
		assertRequestPaths(
				"/groups/1964",
				"/groups/4820",
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/bids/900?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/items/900?datasource=tranquility&language=en&page=1",
				"/meta_groups/15",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	/**
	 * No previous archive. Single auction contract with two bids on two separate pages. Both pages
	 * should be fetched and both bids should appear in the archive.
	 */
	@Test
	@SneakyThrows
	void paginatedBidsNoExistingArchive() {
		var bid1 = bid(950001);
		var bid2 = bid(950002);
		var contract = contract(950).put("type", "auction");
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(950, itemsJson(List.of()))
				.withBids(950, 1, bidsJson(List.of(bid1)))
				.withBids(950, 2, bidsJson(List.of(bid2)))
				.withMetaGroups(NON_ABYSSAL_META_GROUPS_JSON));
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(List.of(), records.get("contract_items.csv"));
		assertEquals(expectedBids(950, List.of(bid1, bid2)), records.get("contract_bids.csv"));
		assertNoSubDataExceptItemsAndBids();
		assertLatestFileMatches();
		assertRequestPaths(
				"/groups/1964",
				"/groups/4820",
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/bids/950?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/bids/950?datasource=tranquility&language=en&page=2",
				"/latest/contracts/public/items/950?datasource=tranquility&language=en&page=1",
				"/meta_groups/15",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	/**
	 * Existing archive has two auction contracts, each with items and bids. The ESI only returns one
	 * of them. The missing auction contract should be removed along with its bids. Items are present in
	 * the archive so that item re-fetching is suppressed (auction contracts with no archive items
	 * trigger a fresh ESI item fetch).
	 */
	@Test
	@SneakyThrows
	void missingAuctionBidsRemovedFromArchive() {
		var itemA = item(1200001, 34);
		var itemB = item(1201001, 35);
		var bidA = bid(1200901);
		var bidB = bid(1201901);
		var contractA = contract(1200).put("type", "auction");
		var contractB = contract(1201).put("type", "auction");

		var existingContracts = sortedByContractId(
				expectedContracts(List.of(contractA), 10000001), expectedContracts(List.of(contractB), 10000001));
		var existingItems = sortedByRecordId(expectedItems(1200, List.of(itemA)), expectedItems(1201, List.of(itemB)));
		var existingBids = sortedByBidId(expectedBids(1200, List.of(bidA)), expectedBids(1201, List.of(bidB)));
		var existingArchive = createExistingArchive(existingContracts, existingItems, existingBids);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contractA)))
				.withBids(1200, bidsJson(List.of(bidA)))
				.withLatestArchive(existingArchive));
		run();

		assertEquals(expectedContracts(List.of(contractA), 10000001), records.get("contracts.csv"));
		assertEquals(expectedBids(1200, List.of(bidA)), records.get("contract_bids.csv"));
		assertNoSubDataExceptItemsAndBids();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/bids/1200?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	/**
	 * Existing archive has an auction contract with items and a bid. The ESI returns that same
	 * contract. Bids are always re-fetched from the ESI (unlike items, which are skipped when the
	 * contract already has known items in the archive).
	 */
	@Test
	@SneakyThrows
	void existingAuctionBidsRefetchedItemsNotRefetched() {
		var itemA = item(1300001, 34);
		var bidA = bid(1300901);
		var contractA = contract(1300).put("type", "auction");

		var existingContracts = expectedContracts(List.of(contractA), 10000001);
		var existingItems = expectedItems(1300, List.of(itemA));
		var existingBids = expectedBids(1300, List.of(bidA));
		var existingArchive = createExistingArchive(existingContracts, existingItems, existingBids);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contractA)))
				.withBids(1300, bidsJson(List.of(bidA)))
				.withLatestArchive(existingArchive));
		run();

		assertEquals(expectedContracts(List.of(contractA), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(1300, List.of(itemA)), records.get("contract_items.csv"));
		assertEquals(expectedBids(1300, List.of(bidA)), records.get("contract_bids.csv"));
		assertNoSubDataExceptItemsAndBids();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/bids/1300?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	/**
	 * Existing archive has an auction contract with items and bids. The ESI returns the same
	 * contract; items are not re-fetched. The bids endpoint returns 404. The old bids from the
	 * archive should be preserved in the new archive.
	 */
	@Test
	@SneakyThrows
	void auctionBids404FallsBackToArchiveBids() {
		var item = item(2000001, 34);
		var bid = bid(2000901);
		var contract = contract(2000).put("type", "auction");

		var existingContracts = expectedContracts(List.of(contract), 10000001);
		var existingItems = expectedItems(2000, List.of(item));
		var existingBids = expectedBids(2000, List.of(bid));
		var existingArchive = createExistingArchive(existingContracts, existingItems, existingBids);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withLatestArchive(existingArchive));
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(2000, List.of(item)), records.get("contract_items.csv"));
		assertEquals(expectedBids(2000, List.of(bid)), records.get("contract_bids.csv"));
		assertNoSubDataExceptItemsAndBids();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/bids/2000?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
	}

	// ############ Dynamic items

	/**
	 * No previous archive. One contract with one abyssal (dynamic) item. Both item_exchange and
	 * auction contracts fetch items. The contract, item, dynamic
	 * item attributes, and effects should all appear in the archive.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void singleDynamicItemNoExistingArchive(String contractType) {
		var typeId = 47804;
		var item = abyssalItem(1400001, 1400001, typeId);
		var contract = contract(1400).put("type", contractType);
		var metaGroupsJson = "{\"meta_group_id\":15,\"type_ids\":[" + typeId + "]}";

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(1400, itemsJson(List.of(item)))
				.withDynamicItems(typeId, 1400001, dynamicItemJson())
				.withType(typeId)
				.withMetaGroups(metaGroupsJson);
		if ("auction".equals(contractType)) {
			d.withBids(1400, bidsJson(List.of()));
		}
		server.setDispatcher(d);
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(1400, List.of(item)), records.get("contract_items.csv"));
		assertEquals(expectedDynamicItems(1400, 1400001), records.get("contract_dynamic_items.csv"));
		assertEquals(
				expectedDynamicAttributes(1400, 1400001), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(expectedDynamicEffects(1400, 1400001), records.get("contract_dynamic_items_dogma_effects.csv"));
		assertEquals(List.of(), records.get("contract_bids.csv"));
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/1400?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/1400?datasource=tranquility&language=en&page=1",
					"/latest/dogma/dynamic/items/47804/1400001/?datasource=tranquility&language=en",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility",
					"/universe/types/47804/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/1400?datasource=tranquility&language=en&page=1",
					"/latest/dogma/dynamic/items/47804/1400001/?datasource=tranquility&language=en",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility",
					"/universe/types/47804/?datasource=tranquility");
		}
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	/**
	 * Mutaplasmids (group 1964) are in the Abyssal meta group but must not trigger dogma fetches.
	 * Even if the type appears in meta group 15, the dogma endpoint must not be called.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void mutaplasmidItemNotFetchedForDogma(String contractType) {
		var mutaplasmidTypeId = 85438;
		var item = abyssalItem(1450001, 1450001, mutaplasmidTypeId);
		var contract = contract(1450).put("type", contractType);
		// Mutaplasmid type appears in meta group 15 but also in group 1964 — must be excluded
		var metaGroupsJson = "{\"meta_group_id\":15,\"type_ids\":[" + mutaplasmidTypeId + "]}";
		var mutaplasmidGroupJson = "{\"group_id\":1964,\"type_ids\":[" + mutaplasmidTypeId + "]}";

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(1450, itemsJson(List.of(item)))
				.withMetaGroups(metaGroupsJson)
				.withMutaplasmidGroup(mutaplasmidGroupJson);
		if ("auction".equals(contractType)) {
			d.withBids(1450, bidsJson(List.of()));
		}
		server.setDispatcher(d);
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(1450, List.of(item)), records.get("contract_items.csv"));
		// No dynamic data — mutaplasmid was excluded from dogma fetching
		assertEquals(List.of(), records.get("contract_dynamic_items.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_effects.csv"));
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/1450?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/1450?datasource=tranquility&language=en&page=1",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/1450?datasource=tranquility&language=en&page=1",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		}
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	/**
	 * Mutaplasmid blueprints (group 4820) are in the Abyssal meta group but are not dynamic items,
	 * so the dogma endpoint must not be called for them.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void mutaplasmidBlueprintItemNotFetchedForDogma(String contractType) {
		var mutaplasmidBlueprintTypeId = 85942;
		var item = abyssalItem(1450001, 1450001, mutaplasmidBlueprintTypeId);
		var contract = contract(1450).put("type", contractType);
		var metaGroupsJson = "{\"meta_group_id\":15,\"type_ids\":[" + mutaplasmidBlueprintTypeId + "]}";
		var mutaplasmidBlueprintGroupJson = "{\"group_id\":4820,\"type_ids\":[" + mutaplasmidBlueprintTypeId + "]}";

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(1450, itemsJson(List.of(item)))
				.withType(mutaplasmidBlueprintTypeId)
				.withMetaGroups(metaGroupsJson)
				.withMutaplasmidBlueprintGroup(mutaplasmidBlueprintGroupJson);
		if ("auction".equals(contractType)) {
			d.withBids(1450, bidsJson(List.of()));
		}
		server.setDispatcher(d);
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(1450, List.of(item)), records.get("contract_items.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_effects.csv"));
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/1450?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/1450?datasource=tranquility&language=en&page=1",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/1450?datasource=tranquility&language=en&page=1",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		}
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	/**
	 * Existing archive has one contract with an abyssal item. ESI returns that contract plus a new
	 * one with another abyssal item. The existing dynamic item should not be re-fetched from the ESI;
	 * only the new contract's dynamic item requires a fetch.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void existingDynamicItemNotRefetched(String contractType) {
		var typeId = 47804;
		var itemA = abyssalItem(1500001, 1500001, typeId);
		var itemB = abyssalItem(1502001, 1502001, typeId);
		var contractA = contract(1500).put("type", contractType);
		var contractB = contract(1502).put("type", contractType);
		var metaGroupsJson = "{\"meta_group_id\":15,\"type_ids\":[" + typeId + "]}";

		var existingContracts = expectedContracts(List.of(contractA), 10000001);
		var existingItems = expectedItems(1500, List.of(itemA));
		var existingDynamic = expectedDynamicItems(1500, 1500001);
		var existingAttributes = expectedDynamicAttributes(1500, 1500001);
		var existingEffects = expectedDynamicEffects(1500, 1500001);
		var existingArchive = createExistingArchive(
				existingContracts, existingItems, List.of(), existingDynamic, existingAttributes, existingEffects);

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contractA, contractB)))
				.withItems(1502, itemsJson(List.of(itemB)))
				.withDynamicItems(typeId, 1502001, dynamicItemJson())
				.withType(typeId)
				.withLatestArchive(existingArchive)
				.withMetaGroups(metaGroupsJson);
		if ("auction".equals(contractType)) {
			d.withBids(1500, bidsJson(List.of())).withBids(1502, bidsJson(List.of()));
		}
		server.setDispatcher(d);
		run();

		assertEquals(
				sortedByContractId(
						expectedContracts(List.of(contractA), 10000001),
						expectedContracts(List.of(contractB), 10000001)),
				records.get("contracts.csv"));
		assertEquals(
				sortedByRecordId(expectedItems(1500, List.of(itemA)), expectedItems(1502, List.of(itemB))),
				records.get("contract_items.csv"));
		assertEquals(
				sortedByItemId(expectedDynamicItems(1500, 1500001), expectedDynamicItems(1502, 1502001)),
				records.get("contract_dynamic_items.csv"));
		assertEquals(
				sortedByItemId(expectedDynamicAttributes(1500, 1500001), expectedDynamicAttributes(1502, 1502001)),
				records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(
				sortedByItemId(expectedDynamicEffects(1500, 1500001), expectedDynamicEffects(1502, 1502001)),
				records.get("contract_dynamic_items_dogma_effects.csv"));
		assertEquals(List.of(), records.get("contract_bids.csv"));
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/1500?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/1502?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/1502?datasource=tranquility&language=en&page=1",
					"/latest/dogma/dynamic/items/47804/1502001/?datasource=tranquility&language=en",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility",
					"/universe/types/47804/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/1502?datasource=tranquility&language=en&page=1",
					"/latest/dogma/dynamic/items/47804/1502001/?datasource=tranquility&language=en",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility",
					"/universe/types/47804/?datasource=tranquility");
		}
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	/**
	 * Existing archive has an abyssal item on contract A, with its dynamic data. The same item ID is
	 * then listed on a new contract B, and contract A is no longer returned by the ESI. The item must
	 * be fetched from the dogma endpoint for contract B, and its dynamic data must be saved under B.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void relistedDynamicItemFetchedForNewContract(String contractType) {
		var typeId = 47804;
		var itemA = abyssalItem(1700001, 1700001, typeId);
		var itemB = abyssalItem(1702001, 1700001, typeId);
		var contractA = contract(1700).put("type", contractType);
		var contractB = contract(1702).put("type", contractType);
		var metaGroupsJson = "{\"meta_group_id\":15,\"type_ids\":[" + typeId + "]}";

		var existingContracts = expectedContracts(List.of(contractA), 10000001);
		var existingItems = expectedItems(1700, List.of(itemA));
		var existingDynamic = expectedDynamicItems(1700, 1700001);
		var existingAttributes = expectedDynamicAttributes(1700, 1700001);
		var existingEffects = expectedDynamicEffects(1700, 1700001);
		var existingArchive = createExistingArchive(
				existingContracts, existingItems, List.of(), existingDynamic, existingAttributes, existingEffects);

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contractB)))
				.withItems(1702, itemsJson(List.of(itemB)))
				.withDynamicItems(typeId, 1700001, dynamicItemJson())
				.withType(typeId)
				.withLatestArchive(existingArchive)
				.withMetaGroups(metaGroupsJson);
		if ("auction".equals(contractType)) {
			d.withBids(1702, bidsJson(List.of()));
		}
		server.setDispatcher(d);
		run();

		assertEquals(expectedContracts(List.of(contractB), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(1702, List.of(itemB)), records.get("contract_items.csv"));
		assertEquals(expectedDynamicItems(1702, 1700001), records.get("contract_dynamic_items.csv"));
		assertEquals(
				expectedDynamicAttributes(1702, 1700001), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(expectedDynamicEffects(1702, 1700001), records.get("contract_dynamic_items_dogma_effects.csv"));
		assertEquals(List.of(), records.get("contract_bids.csv"));
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/1702?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/1702?datasource=tranquility&language=en&page=1",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility",
					"/universe/types/47804/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/items/1702?datasource=tranquility&language=en&page=1",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility",
					"/universe/types/47804/?datasource=tranquility");
		}
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	/**
	 * Existing archive has two contracts, each with an abyssal item. ESI returns only one contract.
	 * The missing contract's dynamic item, attributes, and effects should be removed from the new
	 * archive. Auction contracts always re-fetch bids for retained contracts.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void missingDynamicItemRemovedFromArchive(String contractType) {
		var typeId = 47804;
		var itemA = abyssalItem(1600001, 1600001, typeId);
		var itemB = abyssalItem(1601001, 1601001, typeId);
		var contractA = contract(1600).put("type", contractType);
		var contractB = contract(1601).put("type", contractType);

		var existingContracts = sortedByContractId(
				expectedContracts(List.of(contractA), 10000001), expectedContracts(List.of(contractB), 10000001));
		var existingItems = sortedByRecordId(expectedItems(1600, List.of(itemA)), expectedItems(1601, List.of(itemB)));
		var existingDynamic = sortedByItemId(expectedDynamicItems(1600, 1600001), expectedDynamicItems(1601, 1601001));
		var existingAttributes =
				sortedByItemId(expectedDynamicAttributes(1600, 1600001), expectedDynamicAttributes(1601, 1601001));
		var existingEffects =
				sortedByItemId(expectedDynamicEffects(1600, 1600001), expectedDynamicEffects(1601, 1601001));
		var existingArchive = createExistingArchive(
				existingContracts, existingItems, List.of(), existingDynamic, existingAttributes, existingEffects);

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contractA)))
				.withLatestArchive(existingArchive);
		if ("auction".equals(contractType)) {
			d.withBids(1600, bidsJson(List.of()));
		}
		server.setDispatcher(d);
		run();

		assertEquals(expectedContracts(List.of(contractA), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(1600, List.of(itemA)), records.get("contract_items.csv"));
		assertEquals(expectedDynamicItems(1600, 1600001), records.get("contract_dynamic_items.csv"));
		assertEquals(
				expectedDynamicAttributes(1600, 1600001), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(expectedDynamicEffects(1600, 1600001), records.get("contract_dynamic_items_dogma_effects.csv"));
		assertEquals(List.of(), records.get("contract_bids.csv"));
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/1600?datasource=tranquility&language=en&page=1",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		}
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	/**
	 * Existing archive has one contract with an abyssal item, dynamic data, attributes, and effects.
	 * The contract is no longer returned by the ESI (expired or finalized). All dynamic items,
	 * attributes, and effects belonging to that contract must be cleared from the new archive.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void expiredContractDynamicDataCleared(String contractType) {
		var typeId = 47804;
		var item = abyssalItem(3000001, 3000001, typeId);
		var contract = contract(3000).put("type", contractType);

		var existingContracts = expectedContracts(List.of(contract), 10000001);
		var existingItems = expectedItems(3000, List.of(item));
		var existingDynamic = expectedDynamicItems(3000, 3000001);
		var existingAttributes = expectedDynamicAttributes(3000, 3000001);
		var existingEffects = expectedDynamicEffects(3000, 3000001);
		var existingArchive = createExistingArchive(
				existingContracts, existingItems, List.of(), existingDynamic, existingAttributes, existingEffects);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of()))
				.withLatestArchive(existingArchive));
		run();

		assertEquals(List.of(), records.get("contracts.csv"));
		assertNoSubData();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	/**
	 * No previous archive. One contract with one abyssal item where the ESI returns a non-200
	 * status code. The scrape must succeed and the dynamic item must be absent from the
	 * output files.
	 */
	@ParameterizedTest
	@ValueSource(ints = {400, 404, 500, 520})
	@SneakyThrows
	void abyssalItemFailedFetchAbsentFromOutput(int statusCode) {
		var typeId = 47804;
		var item = abyssalItem(1810001, 1810001, typeId);
		var contract = contract(1810).put("type", "item_exchange");
		var metaGroupsJson = "{\"meta_group_id\":15,\"type_ids\":[" + typeId + "]}";

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(1810, itemsJson(List.of(item)))
				.withDynamicItemError(typeId, 1810001, statusCode)
				.withType(typeId)
				.withMetaGroups(metaGroupsJson);
		server.setDispatcher(d);
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(1810, List.of(item)), records.get("contract_items.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_effects.csv"));
		assertLatestFileMatches();
		assertDataIndex();
	}

	/**
	 * No previous archive. One contract with one abyssal item where the ESI returns a non-200
	 * status code. The error should be logged to Sentry.
	 */
	@ParameterizedTest
	@ValueSource(ints = {400, 404, 500, 520})
	@SneakyThrows
	void abyssalItemFailedLoggedToSentry(int statusCode) {
		var typeId = 47804;
		var item = abyssalItem(1810001, 1810001, typeId);
		var contract = contract(1810).put("type", "item_exchange");
		var metaGroupsJson = "{\"meta_group_id\":15,\"type_ids\":[" + typeId + "]}";

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(1810, itemsJson(List.of(item)))
				.withDynamicItemError(typeId, 1810001, statusCode)
				.withType(typeId)
				.withMetaGroups(metaGroupsJson);
		server.setDispatcher(d);
		run();

		// Sentry event
		assertNotNull(sentryEvent.get());
		assertEquals(
				"Failed to fetch dynamic item: " + statusCode,
				sentryEvent.get().getExceptions().getFirst().getValue());
		assertEquals(SentryLevel.WARNING, sentryEvent.get().getLevel());
		assertEquals("1810", sentryEvent.get().getExtra("contract_id"));
		assertEquals("1810001", sentryEvent.get().getExtra("item_id"));
		assertEquals("47804", sentryEvent.get().getExtra("type_id"));
	}

	/**
	 * Existing archive has dynamic data for an item, but the contract's items are absent from the
	 * archive. Items are re-fetched. When the abyssal item appears, the dynamic store prevents a
	 * new fetch.
	 */
	@Test
	@SneakyThrows
	void existingDynamicItemNotRefetchedWhenContractItemsMissing() {
		var typeId = 47804;
		var item = abyssalItem(1900001, 1900001, typeId);
		var contract = contract(1900).put("type", "item_exchange");
		var metaGroupsJson = "{\"meta_group_id\":15,\"type_ids\":[" + typeId + "]}";

		var existingContracts = expectedContracts(List.of(contract), 10000001);
		var existingDynamic = expectedDynamicItems(1900, 1900001);
		var existingAttributes = expectedDynamicAttributes(1900, 1900001);
		var existingEffects = expectedDynamicEffects(1900, 1900001);
		var existingArchive = createExistingArchive(
				existingContracts, List.of(), List.of(), existingDynamic, existingAttributes, existingEffects);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withItems(1900, itemsJson(List.of(item)))
				.withType(typeId)
				.withLatestArchive(existingArchive)
				.withMetaGroups(metaGroupsJson));
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(1900, List.of(item)), records.get("contract_items.csv"));
		assertEquals(expectedDynamicItems(1900, 1900001), records.get("contract_dynamic_items.csv"));
		assertEquals(
				expectedDynamicAttributes(1900, 1900001), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(expectedDynamicEffects(1900, 1900001), records.get("contract_dynamic_items_dogma_effects.csv"));
		assertEquals(List.of(), records.get("contract_bids.csv"));
		assertLatestFileMatches();
		assertRequestPaths(
				"/groups/1964",
				"/groups/4820",
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/latest/contracts/public/items/1900?datasource=tranquility&language=en&page=1",
				"/meta_groups/15",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility",
				"/universe/types/47804/?datasource=tranquility");
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	/**
	 * Existing archive has a contract with cached items that include an abyssal item, but the dynamic
	 * data is absent (dogma call failed on a prior run). The contract is still active on ESI. Items
	 * must not be re-fetched from ESI, but the dogma endpoint must be called to resolve the missing
	 * roll. The item should appear in the dynamic store in the new archive.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"item_exchange", "auction"})
	@SneakyThrows
	void cachedDynamicItemWithMissingDynamicDataFetchesDogma(String contractType) {
		var typeId = 47804;
		var item = abyssalItem(2500001, 2500001, typeId);
		var contract = contract(2500).put("type", contractType);
		var metaGroupsJson = "{\"meta_group_id\":15,\"type_ids\":[" + typeId + "]}";

		var existingContracts = expectedContracts(List.of(contract), 10000001);
		var existingItems = expectedItems(2500, List.of(item));
		var existingArchive = createExistingArchive(existingContracts, existingItems);

		var d = dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract)))
				.withDynamicItems(typeId, 2500001, dynamicItemJson())
				.withLatestArchive(existingArchive)
				.withMetaGroups(metaGroupsJson);
		if ("auction".equals(contractType)) {
			d.withBids(2500, bidsJson(List.of()));
		}
		server.setDispatcher(d);
		run();

		assertEquals(expectedContracts(List.of(contract), 10000001), records.get("contracts.csv"));
		assertEquals(expectedItems(2500, List.of(item)), records.get("contract_items.csv"));
		assertEquals(expectedDynamicItems(2500, 2500001), records.get("contract_dynamic_items.csv"));
		assertEquals(
				expectedDynamicAttributes(2500, 2500001), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(expectedDynamicEffects(2500, 2500001), records.get("contract_dynamic_items_dogma_effects.csv"));
		assertEquals(List.of(), records.get("contract_bids.csv"));
		assertLatestFileMatches();
		if ("auction".equals(contractType)) {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/contracts/public/bids/2500?datasource=tranquility&language=en&page=1",
					"/latest/dogma/dynamic/items/47804/2500001/?datasource=tranquility&language=en",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		} else {
			assertRequestPaths(
					"/groups/1964",
					"/groups/4820",
					"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
					"/latest/dogma/dynamic/items/47804/2500001/?datasource=tranquility&language=en",
					"/meta_groups/15",
					"/public-contracts/public-contracts-latest.v2.tar.bz2",
					"/universe/regions/10000001/?datasource=tranquility",
					"/universe/regions/?datasource=tranquility");
		}
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	/**
	 * Existing archive has a contract with cached items that include an abyssal item, but the dynamic
	 * data is absent (dogma call failed on a prior run). The contract is no longer present on ESI
	 * (expired). The contract and all its items are deleted; expired contracts are not backfilled.
	 */
	@Test
	@SneakyThrows
	void expiredContractCachedDynamicItemDropped() {
		var typeId = 47804;
		var item = abyssalItem(2700001, 2700001, typeId);
		var contract = contract(2700).put("type", "item_exchange");

		var existingContracts = expectedContracts(List.of(contract), 10000001);
		var existingItems = expectedItems(2700, List.of(item));
		var existingArchive = createExistingArchive(existingContracts, existingItems);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of()))
				.withLatestArchive(existingArchive));
		run();

		assertEquals(List.of(), records.get("contracts.csv"));
		assertNoSubData();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	/**
	 * Existing archive has an abyssal item with its dynamic data, but no corresponding contract
	 * record (the contract was never in the archive). The contract is also absent from ESI. Both the
	 * item and its dynamic data are dangling and must be cleared from the new snapshot.
	 */
	@Test
	@SneakyThrows
	void danglingDynamicItemWithNoContractIsCleared() {
		var typeId = 47804;
		var item = abyssalItem(2800001, 2800001, typeId);
		var danglingItems = expectedItems(2800, List.of(item));
		var danglingDynamic = expectedDynamicItems(2800, 2800001);
		var danglingAttributes = expectedDynamicAttributes(2800, 2800001);
		var danglingEffects = expectedDynamicEffects(2800, 2800001);
		var existingArchive = createExistingArchive(
				List.of(), danglingItems, List.of(), danglingDynamic, danglingAttributes, danglingEffects);

		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of()))
				.withLatestArchive(existingArchive));
		run();

		assertEquals(List.of(), records.get("contracts.csv"));
		assertNoSubData();
		assertLatestFileMatches();
		assertRequestPaths(
				"/latest/contracts/public/10000001?datasource=tranquility&language=en&page=1",
				"/public-contracts/public-contracts-latest.v2.tar.bz2",
				"/universe/regions/10000001/?datasource=tranquility",
				"/universe/regions/?datasource=tranquility");
		assertDataIndex();
		assertNull(sentryEvent.get());
	}

	// --- Run and capture ---

	// ############ ESI availability

	/**
	 * ESI reports a public contracts route as not usable before the run. Nothing is fetched or published.
	 */
	@ParameterizedTest
	@ValueSource(strings = {REGION_ROUTE, ITEMS_ROUTE, BIDS_ROUTE})
	@SneakyThrows
	void skipsWhenContractsRouteDown(String route) {
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract(100))))
				.withRouteStatus(route, "Down"));
		runExpectingSkip();
		assertStatusOnlyRequest();
		assertNoUpload();
	}

	/**
	 * ESI reports the region route as recovering or unknown. The run is skipped.
	 */
	@ParameterizedTest
	@ValueSource(strings = {"Recovering", "Unknown"})
	@SneakyThrows
	void skipsWhenContractsRouteNotOkOrDegraded(String status) {
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract(100))))
				.withRouteStatus(REGION_ROUTE, status));
		runExpectingSkip();
		assertStatusOnlyRequest();
		assertNoUpload();
	}

	/**
	 * The status endpoint fails. The run is skipped.
	 */
	@Test
	@SneakyThrows
	void skipsWhenStatusEndpointFails() {
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract(100))))
				.withStatusEndpointCode(503));
		runExpectingSkip();
		assertStatusOnlyRequest();
		assertNoUpload();
	}

	/**
	 * ESI reports the contracts routes as degraded. Degraded routes still work, so the run completes.
	 */
	@Test
	@SneakyThrows
	void runsWhenContractsRoutesDegraded() {
		var contracts = List.of(contract(100));
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(contracts))
				.withRouteStatus(REGION_ROUTE, "Degraded")
				.withRouteStatus(ITEMS_ROUTE, "Degraded")
				.withRouteStatus(BIDS_ROUTE, "Degraded"));
		run();
		assertEquals(expectedContracts(contracts, 10000001), records.get("contracts.csv"));
		assertLatestFileMatches();
	}

	/**
	 * A region fails on every try and ESI goes down during the run. The run is skipped and nothing is published.
	 */
	@Test
	@Timeout(120)
	@SneakyThrows
	void skipsWhenFetchFailsAndEsiGoesDown() {
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract(100))))
				.withContractFailures(10000001, 503, Integer.MAX_VALUE)
				.withRouteStatusAfterFirstCheck(REGION_ROUTE, "Down"));
		runExpectingSkip();
		assertNoUpload();
	}

	/**
	 * A region fails on every try and ESI stays up. The run fails and nothing is published.
	 */
	@Test
	@Timeout(120)
	@SneakyThrows
	void failsWhenFetchFailsAndEsiStaysUp() {
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(List.of(contract(100))))
				.withContractFailures(10000001, 503, Integer.MAX_VALUE));
		var error = assertThrows(
				Exception.class,
				() -> VirtualThreads.onVirtualThread(() -> scrapePublicContracts
						.setScrapeTime(ZonedDateTime.parse("2020-02-03T04:05:06.89Z"))
						.run()));
		assertFalse(error instanceof CommandSkippedException);
		assertNoUpload();
	}

	/**
	 * A region fails once and then recovers. The run completes with all of the region's contracts.
	 */
	@Test
	@SneakyThrows
	void completesWhenRegionRecoversAfterOneFailure() {
		var contracts = List.of(contract(100), contract(101));
		server.setDispatcher(dispatcher()
				.withRegion(10000001)
				.withContracts(10000001, contractsJson(contracts))
				.withContractFailures(10000001, 503, 1));
		run();
		assertEquals(expectedContracts(contracts, 10000001), records.get("contracts.csv"));
		assertLatestFileMatches();
	}

	private void runExpectingSkip() {
		assertThrows(
				CommandSkippedException.class,
				() -> VirtualThreads.onVirtualThread(() -> scrapePublicContracts
						.setScrapeTime(ZonedDateTime.parse("2020-02-03T04:05:06.89Z"))
						.run()));
	}

	@SneakyThrows
	private void assertStatusOnlyRequest() {
		assertEquals(STATUS_PATH, server.takeRequest().getPath());
		testDataUtil.assertNoMoreRequests(server);
	}

	private void assertNoUpload() {
		assertTrue(mockS3Adapter
				.getTestObject(BUCKET_NAME, LATEST_FILE, dataClient)
				.isEmpty());
		assertTrue(mockS3Adapter
				.getTestObject(BUCKET_NAME, ARCHIVE_FILE, dataClient)
				.isEmpty());
	}

	@SneakyThrows
	private void run() {
		VirtualThreads.onVirtualThread(() -> scrapePublicContracts
				.setScrapeTime(ZonedDateTime.parse("2020-02-03T04:05:06.89Z"))
				.run());
		content = mockS3Adapter
				.getTestObject(BUCKET_NAME, ARCHIVE_FILE, dataClient)
				.orElseThrow();
		records = testDataUtil.readFileMapsFromBz2TarCsv(content);
		var raw = new ArrayList<RecordedRequest>();
		RecordedRequest req;
		while ((req = server.takeRequest(1, TimeUnit.MILLISECONDS)) != null) raw.add(req);
		requestPaths = raw.stream()
				.map(RecordedRequest::getPath)
				.filter(path -> !path.equals(STATUS_PATH))
				.sorted()
				.toList();
	}

	// --- Assertion helpers ---

	private void assertNoSubData() {
		assertEquals(List.of(), records.get("contract_bids.csv"));
		assertEquals(List.of(), records.get("contract_items.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_effects.csv"));
	}

	private void assertNoSubDataExceptItems() {
		assertEquals(List.of(), records.get("contract_bids.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_effects.csv"));
	}

	private void assertNoSubDataExceptItemsAndBids() {
		assertEquals(List.of(), records.get("contract_dynamic_items.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_attributes.csv"));
		assertEquals(List.of(), records.get("contract_dynamic_items_dogma_effects.csv"));
	}

	private void assertLatestFileMatches() {
		mockS3Adapter.assertSameContent(BUCKET_NAME, ARCHIVE_FILE, LATEST_FILE, dataClient);
	}

	private void assertRequestPaths(String... paths) {
		assertEquals(List.of(paths), requestPaths);
	}

	private void assertDataIndex() {
		Mockito.verify(dataIndexHelper)
				.updateIndex(
						S3Url.builder().bucket(BUCKET_NAME).path(LATEST_FILE).build(),
						S3Url.builder().bucket(BUCKET_NAME).path(ARCHIVE_FILE).build());
	}

	// --- Archive builders ---

	@SneakyThrows
	private byte[] createExistingArchive(List<Map<String, String>> contracts) {
		return createExistingArchive(contracts, List.of());
	}

	@SneakyThrows
	private byte[] createExistingArchive(List<Map<String, String>> contracts, List<Map<String, String>> items) {
		return createExistingArchive(contracts, items, List.of());
	}

	@SneakyThrows
	private byte[] createExistingArchive(
			List<Map<String, String>> contracts, List<Map<String, String>> items, List<Map<String, String>> bids) {
		return createExistingArchive(contracts, items, bids, List.of(), List.of(), List.of());
	}

	@SneakyThrows
	private byte[] createExistingArchive(
			List<Map<String, String>> contracts,
			List<Map<String, String>> items,
			List<Map<String, String>> bids,
			List<Map<String, String>> dynamicItems,
			List<Map<String, String>> dogmaAttributes,
			List<Map<String, String>> dogmaEffects) {
		var meta = new ContractsScrapeMeta();
		meta.setDatasource("tranquility");
		meta.setScrapeStart(Instant.parse("2020-01-01T00:00:00Z"));
		meta.setScrapeEnd(Instant.parse("2020-01-01T00:01:00Z"));
		return testDataUtil.createBz2Tar(Map.of(
				"contracts.csv",
				writeCsv(contracts),
				"contract_bids.csv",
				writeCsv(bids),
				"contract_items.csv",
				writeCsv(items),
				"contract_dynamic_items.csv",
				writeCsv(dynamicItems),
				"contract_dynamic_items_dogma_attributes.csv",
				writeCsv(dogmaAttributes),
				"contract_dynamic_items_dogma_effects.csv",
				writeCsv(dogmaEffects),
				"meta.json",
				objectMapper.writeValueAsBytes(meta)));
	}

	private byte[] writeCsv(List<Map<String, String>> rows) {
		if (rows.isEmpty()) return new byte[0];
		var headers = new ArrayList<>(rows.get(0).keySet());
		var sb = new StringBuilder();
		sb.append(String.join(",", headers)).append("\r\n");
		for (var row : rows) {
			var values = headers.stream()
					.map(h -> {
						var v = row.getOrDefault(h, "");
						if (v.contains(",") || v.contains("\"") || v.contains("\r") || v.contains("\n")) {
							v = "\"" + v.replace("\"", "\"\"") + "\"";
						}
						return v;
					})
					.toList();
			sb.append(String.join(",", values)).append("\r\n");
		}
		return sb.toString().getBytes(StandardCharsets.UTF_8);
	}

	// --- Contract builders ---

	/**
	 * Creates a default courier contract ObjectNode with the given contract ID.
	 * Callers can override individual fields via {@link ObjectNode#put} before use.
	 */
	private ObjectNode contract(long contractId) {
		return objectMapper
				.createObjectNode()
				.put("contract_id", contractId)
				.put("type", "courier")
				.put("collateral", 500000000)
				.put("price", 0)
				.put("reward", 1000000)
				.put("volume", 100.5)
				.put("date_issued", "2023-04-03T05:48:04Z")
				.put("date_expired", "2023-05-01T05:48:04Z")
				.put("days_to_complete", 3)
				.put("end_location_id", 60003760L)
				.put("issuer_corporation_id", 1000001)
				.put("issuer_id", 2000001L)
				.put("start_location_id", 60012547L)
				.put("title", "");
	}

	private ObjectNode item(long recordId, int typeId) {
		return objectMapper
				.createObjectNode()
				.put("is_included", true)
				.put("quantity", 1)
				.put("record_id", recordId)
				.put("type_id", typeId);
	}

	private ObjectNode bid(long bidId) {
		return objectMapper
				.createObjectNode()
				.put("amount", 1000000)
				.put("bid_id", bidId)
				.put("date_bid", "2023-04-03T05:48:04Z");
	}

	@SneakyThrows
	private String bidsJson(List<ObjectNode> bids) {
		var array = objectMapper.createArrayNode();
		bids.forEach(array::add);
		return objectMapper.writeValueAsString(array);
	}

	@SneakyThrows
	private List<Map<String, String>> expectedBids(long contractId, List<ObjectNode> bids) {
		var array = objectMapper.createArrayNode();
		bids.forEach(array::add);
		var maps = testDataUtil.readMapsFromJson(new ByteArrayInputStream(objectMapper.writeValueAsBytes(array)));
		maps.forEach(m -> {
			m.put("contract_id", String.valueOf(contractId));
			m.put("http_last_modified", lastModifiedInstant.toString());
		});
		maps.sort(Comparator.comparingLong(m -> Long.parseLong(m.get("bid_id"))));
		return maps;
	}

	@SneakyThrows
	private String itemsJson(List<ObjectNode> items) {
		var array = objectMapper.createArrayNode();
		items.forEach(array::add);
		return objectMapper.writeValueAsString(array);
	}

	@SneakyThrows
	private List<Map<String, String>> expectedItems(long contractId, List<ObjectNode> items) {
		var array = objectMapper.createArrayNode();
		items.forEach(array::add);
		var maps = testDataUtil.readMapsFromJson(new ByteArrayInputStream(objectMapper.writeValueAsBytes(array)));
		maps.forEach(m -> {
			m.put("contract_id", String.valueOf(contractId));
			m.put("http_last_modified", lastModifiedInstant.toString());
		});
		maps.sort(Comparator.comparingLong(m -> Long.parseLong(m.get("record_id"))));
		return maps;
	}

	@SneakyThrows
	private String contractsJson(List<ObjectNode> contracts) {
		var array = objectMapper.createArrayNode();
		contracts.forEach(array::add);
		return objectMapper.writeValueAsString(array);
	}

	@SafeVarargs
	private List<Map<String, String>> sortedByContractId(List<Map<String, String>>... lists) {
		var result = new ArrayList<Map<String, String>>();
		for (var list : lists) result.addAll(list);
		result.sort(Comparator.comparingLong(m -> Long.parseLong(m.get("contract_id"))));
		return result;
	}

	@SafeVarargs
	private List<Map<String, String>> sortedByRecordId(List<Map<String, String>>... lists) {
		var result = new ArrayList<Map<String, String>>();
		for (var list : lists) result.addAll(list);
		result.sort(Comparator.comparingLong(m -> Long.parseLong(m.get("record_id"))));
		return result;
	}

	@SafeVarargs
	private List<Map<String, String>> sortedByBidId(List<Map<String, String>>... lists) {
		var result = new ArrayList<Map<String, String>>();
		for (var list : lists) result.addAll(list);
		result.sort(Comparator.comparingLong(m -> Long.parseLong(m.get("bid_id"))));
		return result;
	}

	@SafeVarargs
	private List<Map<String, String>> sortedByItemId(List<Map<String, String>>... lists) {
		var result = new ArrayList<Map<String, String>>();
		for (var list : lists) result.addAll(list);
		result.sort(Comparator.comparingLong(m -> Long.parseLong(m.get("item_id"))));
		return result;
	}

	@SneakyThrows
	private List<Map<String, String>> expectedContracts(List<ObjectNode> contracts, long regionId) {
		var array = objectMapper.createArrayNode();
		contracts.forEach(array::add);
		var maps = testDataUtil.readMapsFromJson(new ByteArrayInputStream(objectMapper.writeValueAsBytes(array)));
		maps.forEach(m -> {
			m.put("region_id", String.valueOf(regionId));
			m.put("constellation_id", "999");
			m.put("system_id", "999");
			m.put("station_id", "999");
			m.put("http_last_modified", lastModifiedInstant.toString());
		});
		maps.sort(Comparator.comparingLong(m -> Long.parseLong(m.get("contract_id"))));
		return maps;
	}

	private ObjectNode abyssalItem(long recordId, long itemId, int typeId) {
		return item(recordId, typeId).put("item_id", itemId);
	}

	@SneakyThrows
	private String dynamicItemJson() {
		var node = objectMapper
				.createObjectNode()
				.put("created_by", 203457312)
				.put("mutator_type_id", 47801)
				.put("source_type_id", 31928);
		node.set(
				"dogma_attributes",
				objectMapper
						.createArrayNode()
						.add(objectMapper
								.createObjectNode()
								.put("attribute_id", 277)
								.put("value", 1)));
		node.set(
				"dogma_effects",
				objectMapper
						.createArrayNode()
						.add(objectMapper
								.createObjectNode()
								.put("effect_id", 16)
								.put("is_default", false)));
		return objectMapper.writeValueAsString(node);
	}

	private List<Map<String, String>> expectedDynamicItems(long contractId, long itemId) {
		var map = new HashMap<String, String>();
		map.put("created_by", "203457312");
		map.put("mutator_type_id", "47801");
		map.put("source_type_id", "31928");
		map.put("item_id", String.valueOf(itemId));
		map.put("contract_id", String.valueOf(contractId));
		map.put("http_last_modified", lastModifiedInstant.toString());
		return List.of(map);
	}

	private List<Map<String, String>> expectedDynamicAttributes(long contractId, long itemId) {
		var map = new HashMap<String, String>();
		map.put("attribute_id", "277");
		map.put("value", "1");
		map.put("contract_id", String.valueOf(contractId));
		map.put("item_id", String.valueOf(itemId));
		map.put("http_last_modified", lastModifiedInstant.toString());
		return List.of(map);
	}

	private List<Map<String, String>> expectedDynamicEffects(long contractId, long itemId) {
		var map = new HashMap<String, String>();
		map.put("effect_id", "16");
		map.put("is_default", "false");
		map.put("contract_id", String.valueOf(contractId));
		map.put("item_id", String.valueOf(itemId));
		map.put("http_last_modified", lastModifiedInstant.toString());
		return List.of(map);
	}

	// --- Dispatcher builder ---

	private TestDispatcher dispatcher() {
		return new TestDispatcher();
	}

	class TestDispatcher extends Dispatcher {
		private static final Map<Long, String> REGION_NAMES = Map.of(10000001L, "Derelik", 10000002L, "The Forge");

		private final List<Long> regionIds = new ArrayList<>();
		// key: regionId/contractId, value: map of page -> JSON body (-1 = wildcard for all pages)
		private final Map<Long, Map<Integer, String>> contractsByRegionPage = new HashMap<>();
		private final Map<Long, Map<Integer, String>> itemsByContractPage = new HashMap<>();
		private final Map<Long, Map<Integer, String>> bidsByContractPage = new HashMap<>();
		// key: "typeId-itemId"
		private final Map<String, String> dynamicItemsByKey = new HashMap<>();
		private final Set<String> dynamicItem520Keys = new HashSet<>();
		private final Map<String, Integer> dynamicItemErrorCodes = new HashMap<>();
		private final Set<Integer> knownTypeIds = new HashSet<>();
		private String metaGroupsBody;
		private String mutaplasmidGroupBody = "{\"group_id\":1964,\"type_ids\":[]}";
		private String mutaplasmidBlueprintGroupBody = "{\"group_id\":4820,\"type_ids\":[]}";
		private Supplier<MockResponse> latestArchiveSupplier = () -> new MockResponse().setResponseCode(404);
		private final Map<String, String> routeStatuses = new HashMap<>(Map.of(
				REGION_ROUTE, "OK",
				ITEMS_ROUTE, "OK",
				BIDS_ROUTE, "OK"));
		private final Map<String, String> routeStatusesAfterFirstCheck = new HashMap<>();
		private int statusChecks;
		private int statusEndpointCode = 200;
		private final Map<Long, Integer> contractFailureCodes = new HashMap<>();
		private final Map<Long, Integer> contractFailuresLeft = new HashMap<>();

		TestDispatcher withRegion(long id) {
			regionIds.add(id);
			return this;
		}

		TestDispatcher withContracts(long regionId, String jsonBody) {
			contractsByRegionPage
					.computeIfAbsent(regionId, k -> new HashMap<>())
					.put(-1, jsonBody);
			return this;
		}

		TestDispatcher withContracts(long regionId, int page, String jsonBody) {
			contractsByRegionPage
					.computeIfAbsent(regionId, k -> new HashMap<>())
					.put(page, jsonBody);
			return this;
		}

		TestDispatcher withItems(long contractId, String jsonBody) {
			itemsByContractPage
					.computeIfAbsent(contractId, k -> new HashMap<>())
					.put(-1, jsonBody);
			return this;
		}

		TestDispatcher withItems(long contractId, int page, String jsonBody) {
			itemsByContractPage
					.computeIfAbsent(contractId, k -> new HashMap<>())
					.put(page, jsonBody);
			return this;
		}

		TestDispatcher withBids(long contractId, String jsonBody) {
			bidsByContractPage.computeIfAbsent(contractId, k -> new HashMap<>()).put(-1, jsonBody);
			return this;
		}

		TestDispatcher withBids(long contractId, int page, String jsonBody) {
			bidsByContractPage.computeIfAbsent(contractId, k -> new HashMap<>()).put(page, jsonBody);
			return this;
		}

		TestDispatcher withDynamicItems(long typeId, long itemId, String jsonBody) {
			dynamicItemsByKey.put(typeId + "-" + itemId, jsonBody);
			return this;
		}

		TestDispatcher withDynamicItem520(long typeId, long itemId) {
			dynamicItem520Keys.add(typeId + "-" + itemId);
			return this;
		}

		TestDispatcher withDynamicItemError(long typeId, long itemId, int statusCode) {
			dynamicItemErrorCodes.put(typeId + "-" + itemId, statusCode);
			return this;
		}

		TestDispatcher withType(int typeId) {
			knownTypeIds.add(typeId);
			return this;
		}

		TestDispatcher withMetaGroups(String jsonBody) {
			metaGroupsBody = jsonBody;
			return this;
		}

		TestDispatcher withMutaplasmidGroup(String jsonBody) {
			mutaplasmidGroupBody = jsonBody;
			return this;
		}

		TestDispatcher withMutaplasmidBlueprintGroup(String jsonBody) {
			mutaplasmidBlueprintGroupBody = jsonBody;
			return this;
		}

		TestDispatcher withRouteStatus(String route, String status) {
			routeStatuses.put(route, status);
			return this;
		}

		TestDispatcher withRouteStatusAfterFirstCheck(String route, String status) {
			routeStatusesAfterFirstCheck.put(route, status);
			return this;
		}

		TestDispatcher withStatusEndpointCode(int code) {
			statusEndpointCode = code;
			return this;
		}

		TestDispatcher withContractFailures(long regionId, int code, int times) {
			contractFailureCodes.put(regionId, code);
			contractFailuresLeft.put(regionId, times);
			return this;
		}

		private MockResponse statusResponse() {
			statusChecks++;
			if (statusEndpointCode != 200) {
				return new MockResponse().setResponseCode(statusEndpointCode);
			}
			var statuses = new HashMap<>(routeStatuses);
			if (statusChecks > 1) {
				statuses.putAll(routeStatusesAfterFirstCheck);
			}
			var routes = statuses.entrySet().stream()
					.map(e -> String.format(
							"{\"method\":\"GET\",\"path\":\"%s\",\"status\":\"%s\"}", e.getKey(), e.getValue()))
					.collect(Collectors.joining(","));
			return mockJson("{\"routes\":[" + routes + "]}");
		}

		TestDispatcher withLatestArchive(byte[] data) {
			latestArchiveSupplier =
					() -> new MockResponse().setResponseCode(200).setBody(new Buffer().write(data));
			return this;
		}

		@NotNull
		@Override
		public MockResponse dispatch(@NotNull RecordedRequest request) {
			try {
				var path = request.getRequestUrl().encodedPath();
				var segments = request.getRequestUrl().pathSegments();
				var page = request.getRequestUrl().queryParameter("page");
				var pageNum = page != null ? Integer.parseInt(page) : 1;

				switch (path) {
					case "/universe/regions/", "/latest/universe/regions/":
						return mockJson(regionIds.toString());
					case "/public-contracts/public-contracts-latest.v2.tar.bz2":
						return latestArchiveSupplier.get();
					case STATUS_PATH:
						return statusResponse();
					case "/meta_groups/15":
						return metaGroupsBody != null
								? mockJson(metaGroupsBody)
								: new MockResponse().setResponseCode(404);
					case "/groups/1964":
						return mutaplasmidGroupBody != null
								? mockJson(mutaplasmidGroupBody)
								: new MockResponse().setResponseCode(404);
					case "/groups/4820":
						return mutaplasmidBlueprintGroupBody != null
								? mockJson(mutaplasmidBlueprintGroupBody)
								: new MockResponse().setResponseCode(404);
				}
				if (path.startsWith("/universe/regions/") || path.startsWith("/latest/universe/regions/")) {
					var segmentIndex = segments.contains("latest") ? 3 : 2;
					var regionId = Long.parseLong(segments.get(segmentIndex));
					var name = REGION_NAMES.getOrDefault(regionId, "Region " + regionId);
					return mockJson("{\"region_id\":" + regionId + ",\"name\":\"" + name + "\",\"constellations\":[]}");
				}
				if (path.startsWith("/contracts/public/items/") || path.startsWith("/latest/contracts/public/items/")) {
					var segmentIndex = segments.contains("latest") ? 4 : 3;
					var contractId = Long.parseLong(segments.get(segmentIndex));
					var pages = itemsByContractPage.get(contractId);
					if (pages == null) return new MockResponse().setResponseCode(404);
					var body = pages.containsKey(pageNum) ? pages.get(pageNum) : pages.get(-1);
					if (body == null) return new MockResponse().setResponseCode(404);
					var totalPages = pages.containsKey(-1) ? 1 : pages.size();
					return mockJson(body).addHeader("x-pages", String.valueOf(totalPages));
				}
				if (path.startsWith("/contracts/public/bids/") || path.startsWith("/latest/contracts/public/bids/")) {
					var segmentIndex = segments.contains("latest") ? 4 : 3;
					var contractId = Long.parseLong(segments.get(segmentIndex));
					var pages = bidsByContractPage.get(contractId);
					if (pages == null) return new MockResponse().setResponseCode(404);
					var body = pages.containsKey(pageNum) ? pages.get(pageNum) : pages.get(-1);
					if (body == null) return new MockResponse().setResponseCode(404);
					var totalPages = pages.containsKey(-1) ? 1 : pages.size();
					return mockJson(body).addHeader("x-pages", String.valueOf(totalPages));
				}
				if (path.startsWith("/contracts/public/") || path.startsWith("/latest/contracts/public/")) {
					var segmentIndex = segments.contains("latest") ? 3 : 2;
					var regionId = Long.parseLong(segments.get(segmentIndex));
					var failuresLeft = contractFailuresLeft.getOrDefault(regionId, 0);
					if (failuresLeft > 0) {
						contractFailuresLeft.put(regionId, failuresLeft - 1);
						return new MockResponse().setResponseCode(contractFailureCodes.get(regionId));
					}
					var pages = contractsByRegionPage.get(regionId);
					if (pages == null) return new MockResponse().setResponseCode(404);
					var body = pages.containsKey(pageNum) ? pages.get(pageNum) : pages.get(-1);
					if (body == null) return new MockResponse().setResponseCode(404);
					var totalPages = pages.containsKey(-1) ? 1 : pages.size();
					return mockJson(body).addHeader("x-pages", String.valueOf(totalPages));
				}
				if (path.startsWith("/dogma/dynamic/items/") || path.startsWith("/latest/dogma/dynamic/items/")) {
					var segmentIndex = segments.contains("latest") ? 4 : 3;
					var typeId = Long.parseLong(segments.get(segmentIndex));
					var itemId = Long.parseLong(segments.get(segmentIndex + 1));
					var key = typeId + "-" + itemId;
					if (dynamicItem520Keys.contains(key)) return new MockResponse().setResponseCode(520);
					if (dynamicItemErrorCodes.containsKey(key))
						return new MockResponse().setResponseCode(dynamicItemErrorCodes.get(key));
					var body = dynamicItemsByKey.get(key);
					return body != null ? mockJson(body) : new MockResponse().setResponseCode(404);
				}
				if (path.startsWith("/universe/types/")) {
					var typeId = Integer.parseInt(segments.get(2));
					if (knownTypeIds.contains(typeId)) {
						return mockJson("{\"type_id\":" + typeId
								+ ",\"name\":\"Type " + typeId
								+ "\",\"description\":\"\",\"group_id\":1,\"published\":true}");
					}
					return new MockResponse().setResponseCode(404);
				}

				log.error("Unaccounted URL: {}", path);
				return new MockResponse().setResponseCode(404);
			} catch (Exception e) {
				log.error("Error in dispatcher", e);
				return new MockResponse().setResponseCode(500);
			}
		}
	}

	// --- HTTP helpers ---

	@NotNull
	private MockResponse mockJson(String body) {
		return new MockResponse().setResponseCode(200).setBody(body).addHeader("last-modified", lastModified);
	}
}
