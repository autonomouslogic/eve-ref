package com.autonomouslogic.everef.cli.publishrefdata;

import static com.autonomouslogic.everef.test.TestDataUtil.TEST_PORT;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;

import com.autonomouslogic.commons.concurrent.VirtualThreads;
import com.autonomouslogic.everef.model.refdata.RefDataConfig;
import com.autonomouslogic.everef.model.refdata.RefTestConfig;
import com.autonomouslogic.everef.refdata.RefDataMeta;
import com.autonomouslogic.everef.refdata.RefDataMetaFileInfo;
import com.autonomouslogic.everef.test.DaggerTestComponent;
import com.autonomouslogic.everef.test.MockS3Adapter;
import com.autonomouslogic.everef.test.TestDataUtil;
import com.autonomouslogic.everef.util.DataUtil;
import com.autonomouslogic.everef.util.MockScrapeBuilder;
import com.autonomouslogic.everef.util.RefDataUtil;
import com.google.common.collect.Lists;
import java.io.File;
import java.io.FileInputStream;
import java.time.Instant;
import java.util.HashSet;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.stream.Collectors;
import javax.inject.Inject;
import javax.inject.Named;
import lombok.Builder;
import lombok.Singular;
import lombok.SneakyThrows;
import lombok.Value;
import lombok.extern.log4j.Log4j2;
import okhttp3.mockwebserver.Dispatcher;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;
import okio.Buffer;
import org.apache.commons.io.IOUtils;
import org.jetbrains.annotations.NotNull;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junitpioneer.jupiter.SetEnvironmentVariable;
import org.mockito.ArgumentCaptor;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;
import software.amazon.awssdk.services.s3.S3AsyncClient;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

@ExtendWith(MockitoExtension.class)
@Log4j2
@SetEnvironmentVariable(key = "REFERENCE_DATA_PATH", value = "s3://" + PublishRefDataTest.BUCKET_NAME + "/base/")
@SetEnvironmentVariable(key = "DATA_BASE_URL", value = "http://localhost:" + TEST_PORT)
@SetEnvironmentVariable(key = "REF_DATA_BASE_URL", value = "http://localhost:" + TEST_PORT)
public class PublishRefDataTest {
	public static final String BUCKET_NAME = "ref-data-bucket";

	@Inject
	@Named("refdata")
	S3AsyncClient s3;

	@Inject
	MockS3Adapter mockS3Adapter;

	@Inject
	DataUtil dataUtil;

	@Inject
	MockScrapeBuilder mockScrapeBuilder;

	@Inject
	TestDataUtil testDataUtil;

	@Inject
	JsonMapper jsonMapper;

	@Inject
	RefDataUtil refDataUtil;

	MockWebServer server;

	@Inject
	protected PublishRefData publishRefData;

	RefDataMeta meta;
	File refDataFile;

	@BeforeEach
	@SneakyThrows
	void before() {
		DaggerTestComponent.builder().build().inject(this);

		server = new MockWebServer();
		server.setDispatcher(new TestDispatcher());
		server.start(TEST_PORT);

		mockS3Adapter.putTestObject(BUCKET_NAME, "index.html", "test", s3);
		mockS3Adapter.putTestObject(BUCKET_NAME, "extra", "test", s3); // Not deleted, outside base path.
		mockS3Adapter.putTestObject(BUCKET_NAME, "base/index.html", "test", s3);
		mockS3Adapter.putTestObject(
				BUCKET_NAME, "base/types", expectedTypeIndex(), s3); // Not uploaded, content matches.
		mockS3Adapter.putTestObject(BUCKET_NAME, "base/types/645", "test", s3);
		mockS3Adapter.putTestObject(BUCKET_NAME, "base/types/999999999", "test", s3);

		meta = RefDataMeta.builder()
				.buildTime(Instant.parse("2021-01-01T00:00:00Z"))
				.sde(RefDataMetaFileInfo.builder().sha256("abc").build())
				.esi(RefDataMetaFileInfo.builder().sha256("def").build())
				.hoboleaks(RefDataMetaFileInfo.builder().sha256("ghi").build())
				.build();

		refDataFile = mockScrapeBuilder.createTestRefdata();
	}

	@AfterEach
	@SneakyThrows
	void after() {
		server.close();
	}

	@Test
	@SneakyThrows
	void shouldPublishRefData() throws InterruptedException {
		VirtualThreads.onVirtualThread(publishRefData::run);

		var putKeys = mockS3Adapter.getAllPutKeys(BUCKET_NAME, s3);

		var expectedKeys = new HashSet<String>();
		expectedKeys.add("base/meta");
		expectedKeys.add("base/categories/bundle");
		expectedKeys.add("base/market_groups/root");
		expectedKeys.add("base/market_groups/root/bundle");
		for (var config : refDataUtil.loadReferenceDataConfig()) {
			var testConfig = config.getTest();
			assertIndex(config, testConfig, expectedKeys);
			for (var id : testConfig.getIds()) {
				assertFile(id, config, testConfig, expectedKeys);
				if (config.getId().equals("types")) {
					assertTypeBundle(id, config, testConfig, expectedKeys);
				}
				if (config.getId().equals("categories")) {
					assertCategoryBundle(id, config, testConfig, expectedKeys);
				}
				if (config.getId().equals("groups")) {
					assertGroupBundle(id, config, testConfig, expectedKeys);
				}
				if (config.getId().equals("marketGroups")) {
					assertMarketGroupBundle(id, config, testConfig, expectedKeys);
				}
			}
		}

		// `/types` isn't uploaded because it already matches.
		expectedKeys.remove("base/types");
		assertEquals(
				expectedKeys.stream().sorted().collect(Collectors.joining("\n")),
				putKeys.stream().sorted().collect(Collectors.joining("\n")));

		var deleteKeys = mockS3Adapter.getAllDeleteKeys(BUCKET_NAME, s3);
		assertEquals(List.of("base/types/999999999"), deleteKeys);
	}

	@SneakyThrows
	private void assertIndex(RefDataConfig config, RefTestConfig testConfig, Set<String> expectedKeys) {
		var expectedIndex =
				jsonMapper.valueToTree(testConfig.getIds().stream().sorted().toList());
		var path = "base/" + config.getOutputFile();
		expectedKeys.add(path);
		var actualIndex = jsonMapper.readTree(mockS3Adapter
				.getTestObject(BUCKET_NAME, path, s3)
				.orElseThrow(() -> new RuntimeException("Missing path: " + path)));
		assertEquals(expectedIndex.toString(), actualIndex.toString());
	}

	@SneakyThrows
	private void assertFile(Long id, RefDataConfig config, RefTestConfig testConfig, Set<String> expectedKeys) {
		var path = String.format("base/%s/%s", config.getOutputFile(), id);
		expectedKeys.add(path);
		var expectedItem =
				dataUtil.loadJsonResource(String.format("/refdata/refdata/%s-%s.json", testConfig.getFilePrefix(), id));
		var actualItem = jsonMapper.readTree(mockS3Adapter
				.getTestObject(BUCKET_NAME, path, s3)
				.orElseThrow(() -> new RuntimeException("Missing path: " + path)));
		assertEquals(expectedItem, actualItem);
	}

	@SneakyThrows
	private void assertTypeBundle(long id, RefDataConfig config, RefTestConfig testConfig, Set<String> expectedKeys) {
		var path = String.format("base/%s/%s/bundle", config.getOutputFile(), id);
		expectedKeys.add(path);

		// Dominix
		if (id == 645) {
			assertBundle(
					ExpectedBundleIds.builder()
							.typeIds(List.of(
									645L, 22430L, 3336L, 3327L, 33097L, 3332L, 33093L, 3328L, 999L, 34L, 37152L, 43733L,
									37180L, 32307L, 35L, 36L, 37L, 38L, 39L, 40L))
							.attributeIds(List.of(9L, 162L, 182L, 277L, 183L, 278L))
							.skillIds(List.of(3336L, 3327L, 33097L, 3332L, 33093L, 3328L))
							.unitIds(List.of(1L, 133L))
							.iconIds(List.of(67L))
							.marketGroupIds(List.of(81L, 7L, 1376L, 4L))
							.categoryIds(List.of(6L))
							.groupIds(List.of(27L))
							.metaGroupIds(List.of(1L, 2L))
							.build(),
					path);
		}
		// Standup M-Set Basic Large Ship Manufacturing Material Efficiency II
		if (id == 37152) {
			assertBundle(
					ExpectedBundleIds.builder()
							.typeIds(List.of(37152L))
							.attributeIds(List.of(9L, 162L, 182L, 277L, 2355L))
							.skillIds(List.of())
							.unitIds(List.of(1L, 133L))
							.iconIds(List.of(67L))
							.marketGroupIds(List.of())
							.categoryIds(List.of())
							.groupIds(List.of(27L, 513L, 941L))
							.metaGroupIds(List.of())
							.build(),
					path);
		}
		// Armor Energizing Charge
		if (id == 42832) {
			assertBundle(
					ExpectedBundleIds.builder()
							.typeIds(List.of(37150L, 37158L, 42832L, 42874L))
							.attributeIds(List.of(162L, 182L, 183L, 277L, 278L))
							.unitIds(List.of(1L, 133L))
							.categoryIds(List.of(8L))
							.groupIds(List.of(1774L))
							.dbuffIds(List.of(13L))
							.build(),
					path);
		}
		// Standup XL-Set Structure and Component Manufacturing Efficiency I
		if (id == 43704) {
			assertBundle(
					ExpectedBundleIds.builder()
							.typeIds(List.of(43704L, 45548L))
							.attributeIds(List.of(9L, 162L, 182L, 277L, 2355L))
							.skillIds(List.of())
							.unitIds(List.of(1L, 133L))
							.iconIds(List.of(67L))
							.marketGroupIds(List.of())
							.categoryIds(List.of(66L, 23L))
							.groupIds(List.of(1869L, 332L))
							.metaGroupIds(List.of())
							.build(),
					path);
		}
	}

	@SneakyThrows
	private void assertCategoryBundle(
			long id, RefDataConfig config, RefTestConfig testConfig, Set<String> expectedKeys) {
		var path = String.format("base/%s/%s/bundle", config.getOutputFile(), id);
		expectedKeys.add(path);

		if (id == 6) {
			assertBundle(
					ExpectedBundleIds.builder()
							.categoryIds(List.of(6L))
							.groupIds(List.of(27L, 513L, 898L, 941L))
							.build(),
					path);
		}
	}

	@SneakyThrows
	private void assertGroupBundle(long id, RefDataConfig config, RefTestConfig testConfig, Set<String> expectedKeys) {
		var path = String.format("base/%s/%s/bundle", config.getOutputFile(), id);
		expectedKeys.add(path);

		// Only spot-check one complete one.
		if (id == 27) {
			assertBundle(
					ExpectedBundleIds.builder()
							.groupIds(List.of(27L))
							.typeIds(List.of(645L, 32307L))
							.attributeIds(List.of(9L, 162L, 182L, 277L))
							.unitIds(List.of(1L, 133L))
							.iconIds(List.of(67L))
							.metaGroupIds(List.of(1L))
							.build(),
					path);
		}
	}

	@SneakyThrows
	private void assertMarketGroupBundle(
			long id, RefDataConfig config, RefTestConfig testConfig, Set<String> expectedKeys) {
		var path = String.format("base/%s/%s/bundle", config.getOutputFile(), id);
		expectedKeys.add(path);

		if (id == 7) {
			assertBundle(
					ExpectedBundleIds.builder()
							.marketGroupIds(List.of(7L, 81L))
							.unitIds(List.of(133L))
							.build(),
					path);
		} else if (id == 81) {
			assertBundle(
					ExpectedBundleIds.builder()
							.marketGroupIds(List.of(81L))
							.typeIds(List.of(645L))
							.attributeIds(List.of(9L, 162L, 182L, 277L))
							.unitIds(List.of(1L, 133L))
							.iconIds(List.of(67L))
							.metaGroupIds(List.of(1L))
							.build(),
					path);
		}
	}

	@SneakyThrows
	private void assertBundle(ExpectedBundleIds expectedBundleIds, String path) {
		var expectedBundle = buildTestBundle(expectedBundleIds);

		var actualItem = jsonMapper.readTree(mockS3Adapter
				.getTestObject(BUCKET_NAME, path, s3)
				.orElseThrow(() -> new RuntimeException("Missing path: " + path)));

		var knownBundleFields = Set.of(
				"types",
				"dogma_attributes",
				"skills",
				"units",
				"icons",
				"market_groups",
				"categories",
				"groups",
				"meta_groups",
				"dbuffs");
		var unknownFields = Lists.newArrayList(actualItem.propertyNames()).stream()
				.filter(o -> !knownBundleFields.contains(o))
				.toList();
		assertEquals(List.of(), unknownFields);

		assertExpectedBundleIds(expectedBundleIds.getTypeIds(), actualItem, "types", path);
		assertExpectedBundleIds(expectedBundleIds.getAttributeIds(), actualItem, "dogma_attributes", path);
		assertExpectedBundleIds(expectedBundleIds.getSkillIds(), actualItem, "skills", path);
		assertExpectedBundleIds(expectedBundleIds.getUnitIds(), actualItem, "units", path);
		assertExpectedBundleIds(expectedBundleIds.getIconIds(), actualItem, "icons", path);
		assertExpectedBundleIds(expectedBundleIds.getMarketGroupIds(), actualItem, "market_groups", path);
		assertExpectedBundleIds(expectedBundleIds.getCategoryIds(), actualItem, "categories", path);
		assertExpectedBundleIds(expectedBundleIds.getGroupIds(), actualItem, "groups", path);
		assertExpectedBundleIds(expectedBundleIds.getMetaGroupIds(), actualItem, "meta_groups", path);
		assertExpectedBundleIds(expectedBundleIds.getDbuffIds(), actualItem, "dbuffs", path);

		assertEquals(expectedBundle, actualItem);
	}

	private void assertExpectedBundleIds(List<Long> expectedIds, JsonNode bundle, String rootField, String path) {
		var expected = Optional.ofNullable(expectedIds).orElse(List.of()).stream()
				.sorted()
				.toList();
		var supplied = Lists.newArrayList(Optional.ofNullable(bundle.get(rootField))
						.map(JsonNode::propertyNames)
						.orElse(java.util.Collections.emptySet()))
				.stream()
				.map(e -> Long.parseLong(e))
				.sorted()
				.toList();
		assertEquals(expected, supplied, rootField + " on " + path);
	}

	private ObjectNode buildTestBundle(ExpectedBundleIds expectedBundleIds) {
		var typeIds = expectedBundleIds.getTypeIds();
		var attributeIds = expectedBundleIds.getAttributeIds();
		var skillIds = expectedBundleIds.getSkillIds();
		var unitIds = expectedBundleIds.getUnitIds();
		var iconIds = expectedBundleIds.getIconIds();
		var marketGroupIds = expectedBundleIds.getMarketGroupIds();
		var categoryIds = expectedBundleIds.getCategoryIds();
		var groupIds = expectedBundleIds.getGroupIds();
		var metaGroupIds = expectedBundleIds.getMetaGroupIds();
		var dbuffIds = expectedBundleIds.getDbuffIds();

		var bundle = jsonMapper.createObjectNode();
		if (typeIds != null && !typeIds.isEmpty()) {
			var container = bundle.putObject("types");
			for (long id : typeIds) {
				container.set(
						Long.toString(id),
						dataUtil.loadJsonResource(String.format("/refdata/refdata/type-%s.json", id)));
			}
		}
		if (attributeIds != null && !attributeIds.isEmpty()) {
			var container = bundle.putObject("dogma_attributes");
			for (long id : attributeIds) {
				container.set(
						Long.toString(id),
						dataUtil.loadJsonResource(String.format("/refdata/refdata/dogma-attribute-%s.json", id)));
			}
		}
		if (skillIds != null && !skillIds.isEmpty()) {
			var container = bundle.putObject("skills");
			for (long id : skillIds) {
				container.set(
						Long.toString(id),
						dataUtil.loadJsonResource(String.format("/refdata/refdata/skill-%s.json", id)));
			}
		}
		if (unitIds != null && !unitIds.isEmpty()) {
			var container = bundle.putObject("units");
			for (long id : unitIds) {
				container.set(
						Long.toString(id),
						dataUtil.loadJsonResource(String.format("/refdata/refdata/unit-%s.json", id)));
			}
		}
		if (iconIds != null && !iconIds.isEmpty()) {
			var container = bundle.putObject("icons");
			for (long id : iconIds) {
				container.set(
						Long.toString(id),
						dataUtil.loadJsonResource(String.format("/refdata/refdata/icon-%s.json", id)));
			}
		}
		if (marketGroupIds != null && !marketGroupIds.isEmpty()) {
			var container = bundle.putObject("market_groups");
			for (long id : marketGroupIds) {
				container.set(
						Long.toString(id),
						dataUtil.loadJsonResource(String.format("/refdata/refdata/market-group-%s.json", id)));
			}
		}
		if (categoryIds != null && !categoryIds.isEmpty()) {
			var container = bundle.putObject("categories");
			for (long id : categoryIds) {
				container.set(
						Long.toString(id),
						dataUtil.loadJsonResource(String.format("/refdata/refdata/category-%s.json", id)));
			}
		}
		if (groupIds != null && !groupIds.isEmpty()) {
			var container = bundle.putObject("groups");
			for (long id : groupIds) {
				container.set(
						Long.toString(id),
						dataUtil.loadJsonResource(String.format("/refdata/refdata/group-%s.json", id)));
			}
		}
		if (metaGroupIds != null && !metaGroupIds.isEmpty()) {
			var container = bundle.putObject("meta_groups");
			for (long id : metaGroupIds) {
				container.set(
						Long.toString(id),
						dataUtil.loadJsonResource(String.format("/refdata/refdata/meta-group-%s.json", id)));
			}
		}
		if (dbuffIds != null && !dbuffIds.isEmpty()) {
			var container = bundle.putObject("dbuffs");
			for (long id : dbuffIds) {
				container.set(
						Long.toString(id),
						dataUtil.loadJsonResource(String.format("/refdata/refdata/dbuff-%s.json", id)));
			}
		}
		return bundle;
	}

	@Test
	@SneakyThrows
	void shouldNotPublishRefDataIfThereNoUpdate() {
		refDataFile = mockScrapeBuilder.createTestRefdata(meta);
		VirtualThreads.onVirtualThread(() -> publishRefData.run());

		var putKeys = mockS3Adapter.getAllPutKeys(BUCKET_NAME, s3);
		var deleteKeys = mockS3Adapter.getAllDeleteKeys(BUCKET_NAME, s3);
		assertEquals(List.of(), putKeys);
		assertEquals(List.of(), deleteKeys);
	}

	@Test
	@SneakyThrows
	void shouldNotifyDiscord() {
		meta = RefDataMeta.builder()
				.buildTime(Instant.parse("2021-01-01T00:00:00Z"))
				.sde(RefDataMetaFileInfo.builder().sha256("abc").version(101L).build())
				.esi(RefDataMetaFileInfo.builder().sha256("def").build())
				.hoboleaks(RefDataMetaFileInfo.builder()
						.sha256("ghi")
						.version(102L)
						.build())
				.build();

		refDataFile = mockScrapeBuilder.createTestRefdata(RefDataMeta.builder()
				.buildTime(Instant.parse("2022-01-01T00:00:00Z"))
				.sde(RefDataMetaFileInfo.builder().sha256("abc").version(201L).build())
				.esi(RefDataMetaFileInfo.builder().sha256("def2").build())
				.hoboleaks(RefDataMetaFileInfo.builder()
						.sha256("ghi2")
						.version(202L)
						.build())
				.build());

		var spyNotifier = Mockito.spy(publishRefData.discordNotifier);
		publishRefData.discordNotifier = spyNotifier;

		VirtualThreads.onVirtualThread(publishRefData::run);

		var captor = ArgumentCaptor.forClass(String.class);
		Mockito.verify(spyNotifier).notifyDiscord(captor.capture());
		assertEquals("Reference data published - SDE: 201, Hoboleaks: 202)", captor.getValue());
	}

	@Test
	@SneakyThrows
	@SetEnvironmentVariable(key = "FORCE_REF_DATA", value = "true")
	void shouldNotReuploadUnchangedFilesWhenForced() {
		var spyAdapter = Mockito.spy(mockS3Adapter);
		publishRefData.s3Adapter = spyAdapter;

		VirtualThreads.onVirtualThread(publishRefData::run);
		Mockito.clearInvocations(spyAdapter);

		// Forced, so shouldUpdate() returns true and the whole render/upload pipeline runs again, but
		// nothing in the source data changed, so every rendered file's bytes (and hence MD5) should come out
		// identical to what's already in the bucket. filterExisting should skip all of them.
		VirtualThreads.onVirtualThread(publishRefData::run);

		Mockito.verify(spyAdapter, Mockito.never()).putObject(any(), any(byte[].class), eq(s3));
		// B2-style directory marker entries (created alongside every put, see MockS3Adapter.putDirectory)
		// aren't part of the rendered file set, so they're always cleaned up on the following run; that's
		// unrelated to this fix. Only object (non-directory-marker) deletes would indicate a real re-publish.
		Mockito.verify(spyAdapter, Mockito.never())
				.deleteObject(argThat(req -> req != null && !req.key().endsWith("/")), eq(s3));
	}

	@Test
	@SneakyThrows
	void shouldRetryAllFilesIfPreviousRunFailedPartway() {
		var failingPath = "base/types/645";
		var spyAdapter = Mockito.spy(mockS3Adapter);
		Mockito.doThrow(new RuntimeException("Simulated upload failure"))
				.when(spyAdapter)
				.putObject(argThat(req -> req != null && failingPath.equals(req.key())), any(byte[].class), eq(s3));
		publishRefData.s3Adapter = spyAdapter;

		assertThrows(Exception.class, () -> VirtualThreads.onVirtualThread(publishRefData::run));

		assertEquals(Optional.empty(), mockS3Adapter.getTestObject(BUCKET_NAME, "base/meta", s3));
		var putKeysAfterFailure = mockS3Adapter.getAllPutKeys(BUCKET_NAME, s3);
		assertEquals(false, putKeysAfterFailure.contains(failingPath));

		publishRefData.s3Adapter = mockS3Adapter;
		VirtualThreads.onVirtualThread(() -> publishRefData.run());

		var putKeysAfterRetry = mockS3Adapter.getAllPutKeys(BUCKET_NAME, s3);
		assertEquals(true, putKeysAfterRetry.contains("base/meta"));
		assertEquals(true, putKeysAfterRetry.contains(failingPath));
	}

	@SneakyThrows
	private String expectedTypeIndex() {
		var types = refDataUtil.loadReferenceDataConfig().stream()
				.filter(config -> config.getOutputFile().equals("types"))
				.findFirst()
				.orElseThrow();
		var ids = types.getTest().getIds().stream().sorted().toList();
		var json = jsonMapper.writeValueAsString(ids);
		return json;
	}

	class TestDispatcher extends Dispatcher {
		@NotNull
		@Override
		public MockResponse dispatch(@NotNull RecordedRequest request) throws InterruptedException {
			try {
				var path = request.getRequestUrl().encodedPath();
				log.info("Path: {}", path);
				switch (path) {
					case "/reference-data/reference-data-latest.tar.xz":
						return new MockResponse()
								.setResponseCode(200)
								.setBody(new Buffer().write(IOUtils.toByteArray(new FileInputStream(refDataFile))));
					case "/meta":
						return new MockResponse()
								.setResponseCode(200)
								.setBody(new Buffer().write(jsonMapper.writeValueAsBytes(meta)));
				}
				return new MockResponse().setResponseCode(404);
			} catch (Exception e) {
				log.error("Error in dispatcher", e);
				return new MockResponse().setResponseCode(500);
			}
		}
	}

	@Value
	@Builder
	private static class ExpectedBundleIds {
		@Singular
		List<Long> typeIds;

		@Singular
		List<Long> attributeIds;

		@Singular
		List<Long> skillIds;

		@Singular
		List<Long> unitIds;

		@Singular
		List<Long> iconIds;

		@Singular
		List<Long> marketGroupIds;

		@Singular
		List<Long> categoryIds;

		@Singular
		List<Long> groupIds;

		@Singular
		List<Long> metaGroupIds;

		@Singular
		List<Long> dbuffIds;
	}
}
