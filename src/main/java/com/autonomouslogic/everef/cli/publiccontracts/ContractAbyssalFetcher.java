package com.autonomouslogic.everef.cli.publiccontracts;

import com.autonomouslogic.everef.esi.EsiHelper;
import com.autonomouslogic.everef.esi.EsiUrl;
import com.autonomouslogic.everef.esi.UniverseEsi;
import com.autonomouslogic.everef.http.OkHttpWrapper;
import com.autonomouslogic.everef.mvstore.JsonNodeMap;
import com.autonomouslogic.everef.openapi.refdata.api.RefdataApi;
import com.autonomouslogic.everef.openapi.refdata.invoker.ApiException;
import com.autonomouslogic.everef.util.JsonUtil;
import io.reactivex.rxjava3.core.Completable;
import io.reactivex.rxjava3.core.Flowable;
import io.reactivex.rxjava3.core.Single;
import io.sentry.Sentry;
import io.sentry.SentryLevel;
import java.time.Instant;
import java.time.ZonedDateTime;
import java.util.List;
import java.util.Map;
import javax.inject.Inject;
import lombok.Setter;
import lombok.extern.log4j.Log4j2;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

/**
 * Fetches Abyssal traits for items.
 */
@Log4j2
public class ContractAbyssalFetcher {
	private static final long ABYSSAL_META_GROUP = 15;
	private static final long MUTAPLASMID_GROUP = 1964;
	private static final long MUTAPLASMID_BLUEPRINT_GROUP = 4820;

	@Inject
	protected EsiHelper esiHelper;

	@Inject
	protected OkHttpWrapper okHttpWrapper;

	@Inject
	protected UniverseEsi universeEsi;

	@Inject
	protected RefdataApi refdataApi;

	@Setter
	private Map<Long, JsonNode> dynamicItemsStore;

	@Setter
	private JsonNodeMap<String> dogmaEffectsStore;

	@Setter
	private JsonNodeMap<String> dogmaAttributesStore;

	private List<Long> abyssalTypeIds;

	@Inject
	protected ContractAbyssalFetcher() {}

	/**
	 * For cached contracts where items are already known, retry fetching dogma for abyssal items
	 * that are missing dynamic data (e.g., a prior dogma call failed). Skips verifyType since the
	 * item was already stored in the archive and its type is known to be valid. Does nothing if no
	 * candidates are found, avoiding the meta groups API call entirely for non-abyssal contracts.
	 */
	public void retryMissingDogmaForCachedItems(long contractId, List<ObjectNode> cachedItems) {
		// Regular items never have item_id set; abyssal items always do. This filters non-abyssal
		// items without needing to call initAbyssalTypes() (which requires a network request).
		var candidates = cachedItems.stream()
				.filter(item -> !JsonUtil.isNull(item.get("item_id")))
				.filter(item -> !JsonUtil.isNullOrEmpty(item.get("type_id")))
				.filter(item -> JsonUtil.toBoolean(item.get("is_included")))
				.filter(item -> JsonUtil.compareLongs(item.get("quantity"), 1) <= 0)
				.filter(this::isItemNotSeen)
				.toList();
		if (candidates.isEmpty()) {
			return;
		}
		try {
			initAbyssalTypes();
		} catch (ApiException e) {
			log.warn(
					"Failed to load abyssal type IDs, skipping dogma retry for contract {}: {}",
					contractId,
					e.getMessage());
			return;
		}
		Flowable.fromIterable(candidates)
				.filter(item -> abyssalTypeIds.contains(item.get("type_id").asLong()))
				.flatMapCompletable(
						item -> {
							long itemId = item.get("item_id").asLong();
							long typeId = item.get("type_id").asLong();
							return resolveDynamicItem(contractId, typeId, itemId);
						},
						false,
						1)
				.blockingAwait();
	}

	public Completable apply(long contractId, Flowable<ObjectNode> in) {
		return Completable.defer(() -> {
			initAbyssalTypes();
			return in.flatMap(item -> isPotentialAbyssalItem(item).flatMapPublisher(isAbyssal -> {
						return isAbyssal ? Flowable.just(item) : Flowable.empty();
					}))
					.filter(item -> isItemNotSeen(item))
					.flatMapCompletable(
							item -> {
								long itemId = item.get("item_id").longValue();
								long typeId = item.get("type_id").longValue();
								return resolveDynamicItem(contractId, typeId, itemId);
							},
							false,
							1);
		});
	}

	public Single<Boolean> isPotentialAbyssalItem(ObjectNode item) {
		return Single.defer(() -> {
			if (JsonUtil.isNull(item.get("item_id"))) {
				return Single.just(false);
			}
			if (JsonUtil.isNullOrEmpty(item.get("type_id"))) {
				return Single.just(false);
			}
			if (!JsonUtil.toBoolean(item.get("is_included"))) {
				return Single.just(false);
			}
			if (JsonUtil.compareLongs(item.get("quantity"), 1) > 0) {
				return Single.just(false);
			}
			if (!abyssalTypeIds.contains(item.get("type_id").asLong())) {
				return Single.just(false);
			}
			return verifyType(item);
		});
	}

	private Single<Boolean> verifyType(ObjectNode item) {
		var typeId = item.get("type_id").asInt();
		var typeOpt = universeEsi.getType(typeId);
		return Single.just(typeOpt.isPresent());
	}

	private boolean isItemNotSeen(ObjectNode item) {
		var dynamicItem = dynamicItemsStore.get(ContractsFileBuilder.DYNAMIC_ITEM_ID.apply(item));
		return dynamicItem == null
				|| dynamicItem.get("contract_id").asLong()
						!= item.get("contract_id").asLong();
	}

	private Completable resolveDynamicItem(long contractId, long typeId, long itemId) {
		if (dynamicItemsStore.containsKey(itemId)) {
			return Completable.fromAction(() -> relinkDynamicItem(contractId, itemId));
		}
		return fetchDynamicItem(contractId, typeId, itemId);
	}

	/**
	 * Dynamic attributes never change for an item ID, so a stored copy from another contract is reused.
	 */
	private void relinkDynamicItem(long contractId, long itemId) {
		var dynamicItem = (ObjectNode) dynamicItemsStore.get(itemId);
		dynamicItem.put("contract_id", contractId);
		dynamicItemsStore.put(itemId, dynamicItem);
		relinkDogmaSub(dogmaAttributesStore, contractId, itemId);
		relinkDogmaSub(dogmaEffectsStore, contractId, itemId);
	}

	private void relinkDogmaSub(JsonNodeMap<String> store, long contractId, long itemId) {
		var prefix = ContractsFileBuilder.dogmaKeyPrefix(itemId);
		var entries = store.scanFrom(prefix)
				.takeWhile(entry -> entry.getKey().startsWith(prefix))
				.toList();
		for (var entry : entries) {
			((ObjectNode) entry.getValue()).put("contract_id", contractId);
			store.put(entry.getKey(), entry.getValue());
		}
	}

	private Completable fetchDynamicItem(long contractId, long typeId, long itemId) {
		var esiUrl = EsiUrl.builder()
				.urlPath(String.format("/dogma/dynamic/items/%s/%s/", typeId, itemId))
				.build();
		var r = esiHelper.fetch(esiUrl);
		return Completable.fromAction(() -> {
					int statusCode = r.code();
					if (statusCode == 200) {
						var dynamicItem = (ObjectNode) esiHelper.decodeResponse(r);
						var lastModified = okHttpWrapper
								.getLastModified(r)
								.map(ZonedDateTime::toInstant)
								.orElse(null);
						saveDynamicItem(contractId, itemId, dynamicItem, lastModified);
					} else {
						var msg = String.format("Failed to fetch dynamic item: %d", statusCode);
						log.warn(
								"Failed to fetch dynamic item for contract {} item {} type {}: {}",
								contractId,
								itemId,
								typeId,
								statusCode);
						Sentry.captureException(new RuntimeException(msg), scope -> {
							scope.setLevel(SentryLevel.WARNING);
							scope.setExtra("contract_id", String.valueOf(contractId));
							scope.setExtra("item_id", String.valueOf(itemId));
							scope.setExtra("type_id", String.valueOf(typeId));
						});
					}
				})
				.doFinally(() -> r.close());
	}

	private void saveDynamicItem(long contractId, long itemId, ObjectNode dynamicItem, Instant lastModified) {
		dynamicItem.put("item_id", itemId);
		dynamicItem.put("contract_id", contractId);
		dynamicItem.put("http_last_modified", lastModified.toString());
		var dogmaAttributes = (ArrayNode) dynamicItem.get("dogma_attributes");
		var dogmaEffects = (ArrayNode) dynamicItem.get("dogma_effects");
		dynamicItem.remove("dogma_attributes");
		dynamicItem.remove("dogma_effects");
		dynamicItemsStore.put(ContractsFileBuilder.DYNAMIC_ITEM_ID.apply(dynamicItem), dynamicItem);

		// Save sub values.
		for (var dogmaAttribute : dogmaAttributes) {
			saveDogmaAttribute(contractId, itemId, (ObjectNode) dogmaAttribute, lastModified);
		}
		for (var dogmaEffect : dogmaEffects) {
			saveDogmaEffect(contractId, itemId, (ObjectNode) dogmaEffect, lastModified);
		}
	}

	private void saveDogmaAttribute(long contractId, long itemId, ObjectNode dogmaAttribute, Instant lastModified) {
		dogmaAttribute.put("contract_id", contractId);
		dogmaAttribute.put("item_id", itemId);
		dogmaAttribute.put("http_last_modified", lastModified.toString());
		dogmaAttributesStore.put(ContractsFileBuilder.DOGMA_ATTRIBUTE_ID.apply(dogmaAttribute), dogmaAttribute);
	}

	private void saveDogmaEffect(long contractId, long itemId, ObjectNode dogmaEffect, Instant lastModified) {
		dogmaEffect.put("contract_id", contractId);
		dogmaEffect.put("item_id", itemId);
		dogmaEffect.put("http_last_modified", lastModified.toString());
		dogmaEffectsStore.put(ContractsFileBuilder.DOGMA_EFFECT_ID.apply(dogmaEffect), dogmaEffect);
	}

	private void initAbyssalTypes() throws ApiException {
		if (abyssalTypeIds != null) {
			return;
		}
		var allAbyssalTypeIds = refdataApi.getMetaGroup(ABYSSAL_META_GROUP).getTypeIds();
		var mutaplasmidTypeIds = refdataApi.getGroup(MUTAPLASMID_GROUP).getTypeIds();
		var mutaplasmidBlueprintTypeIds =
				refdataApi.getGroup(MUTAPLASMID_BLUEPRINT_GROUP).getTypeIds();
		abyssalTypeIds = allAbyssalTypeIds.stream()
				.filter(id -> !mutaplasmidTypeIds.contains(id))
				.filter(id -> !mutaplasmidBlueprintTypeIds.contains(id))
				.toList();
		log.trace(
				"Loaded {} abyssal type IDs ({} mutaplasmids and {} mutaplasmid blueprints excluded)",
				abyssalTypeIds.size(),
				mutaplasmidTypeIds.size(),
				mutaplasmidBlueprintTypeIds.size());
	}
}
