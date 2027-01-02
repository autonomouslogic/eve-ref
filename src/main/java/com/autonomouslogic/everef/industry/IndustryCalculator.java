package com.autonomouslogic.everef.industry;

import static com.autonomouslogic.everef.industry.IndustryConstants.MAX_ME;
import static com.autonomouslogic.everef.industry.IndustryConstants.MAX_TE;

import com.autonomouslogic.everef.data.LoadedRefData;
import com.autonomouslogic.everef.model.IndustryDecryptor;
import com.autonomouslogic.everef.model.IndustryRig;
import com.autonomouslogic.everef.model.IndustryStructure;
import com.autonomouslogic.everef.model.api.CopyingCost;
import com.autonomouslogic.everef.model.api.IndustryCost;
import com.autonomouslogic.everef.model.api.IndustryCostInput;
import com.autonomouslogic.everef.model.api.InventionCost;
import com.autonomouslogic.everef.model.api.ProductionCost;
import com.autonomouslogic.everef.refdata.Blueprint;
import com.autonomouslogic.everef.refdata.BlueprintMaterial;
import com.autonomouslogic.everef.refdata.InventoryType;
import com.autonomouslogic.everef.service.EsiMarketPriceService;
import com.autonomouslogic.everef.util.EveConstants;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import javax.inject.Inject;
import javax.inject.Provider;
import lombok.NonNull;
import lombok.Setter;
import lombok.extern.log4j.Log4j2;

@Log4j2
public class IndustryCalculator {
	@Inject
	protected EsiMarketPriceService esiMarketPriceService;

	@Inject
	protected Provider<ManufactureCalculator> manufactureCalculatorProvider;

	@Inject
	protected Provider<InventionCalculator> inventionCalculatorProvider;

	@Inject
	protected Provider<CopyingCalculator> copyingCalculatorProvider;

	@Inject
	protected IndustryMath industryMath;

	@Setter
	@NonNull
	private LoadedRefData refData;

	@Setter
	@NonNull
	private IndustryCostInput industryCostInput;

	@Setter
	@NonNull
	private InventoryType productType;

	@Setter
	@NonNull
	private Blueprint blueprint;

	@Setter
	private IndustryDecryptor decryptor;

	@Setter
	private IndustryStructure structure;

	@Setter
	private List<IndustryRig> rigs;

	private IndustryCost.IndustryCostBuilder cost;

	@Inject
	protected IndustryCalculator() {}

	public IndustryCost calc() {
		Objects.requireNonNull(industryCostInput, "industryCostInput");
		Objects.requireNonNull(blueprint, "blueprint");

		cost = IndustryCost.builder();
		if (productType != null) {
			return calculateFromProduct();
		} else {
			return calculateFromBlueprint();
		}
	}

	private IndustryCost calculateFromProduct() {
		boolean isBlueprint = Optional.ofNullable(productType.getBlueprint()).orElse(false);
		if (!isBlueprint) {
			if (blueprint.getActivities().containsKey("manufacturing")) {
				var manufacturingCost = calculateManufacturing();
				var inventionCost = calculateInventionForManufacturing(manufacturingCost);
				if (inventionCost != null) {
					addInvention(inventionCost);
					var me = Optional.ofNullable(industryCostInput.getMe());
					var te = Optional.ofNullable(industryCostInput.getTe());
					if (me.isEmpty() || te.isEmpty()) {
						manufacturingCost = calculateManufacturing(
								me.orElse(inventionCost.getMe()), te.orElse(inventionCost.getTe()));
					}
					var copyingCost = calculateCopyingForInvention(inventionCost);
					addCopying(copyingCost);
				} else if (productType.getMetaGroupId() == null
						|| productType.getMetaGroupId() == EveConstants.TECH_1_META_GROUP_ID) {
					var copyingCost = calculateCopying();
					addCopying(copyingCost);
				}
				addManufacturing(manufacturingCost);
			} else if (blueprint.getActivities().containsKey("reaction")) {
				var reactionCost = calculateReaction();
				addReaction(reactionCost);
			}
		} else {
			var inventionCost = calculateInvention();
			if (inventionCost != null) {
				addInvention(inventionCost);
				var copyingCost = calculateCopyingForInvention(inventionCost);
				addCopying(copyingCost);
			}
		}
		return cost.build();
	}

	private IndustryCost calculateFromBlueprint() {
		var manufacturing = blueprint.getActivities().get("manufacturing");
		if (manufacturing != null && manufacturing.getProducts() != null) {
			for (Map.Entry<Long, BlueprintMaterial> entry :
					manufacturing.getProducts().entrySet()) {
				var productType = refData.getType(entry.getValue().getTypeId());
				if (productType == null) {
					log.warn(
							"Blueprint {} manufacturing product type {} not found in ref data, skipping",
							blueprint.getBlueprintTypeId(),
							entry.getValue().getTypeId());
					continue;
				}
				var manufacturingCost = calculateManufacturing(
						productType,
						blueprint,
						industryCostInput.getRuns(),
						industryCostInput.getMe(),
						industryCostInput.getTe());
				addManufacturing(manufacturingCost);
			}
		}

		var reaction = blueprint.getActivities().get("reaction");
		if (reaction != null && reaction.getProducts() != null) {
			for (Map.Entry<Long, BlueprintMaterial> entry :
					reaction.getProducts().entrySet()) {
				var productType = refData.getType(entry.getValue().getTypeId());
				if (productType == null) {
					log.warn(
							"Blueprint {} reaction product type {} not found in ref data, skipping",
							blueprint.getBlueprintTypeId(),
							entry.getValue().getTypeId());
					continue;
				}
				var manufacturingCost = calculateReaction(productType, blueprint, industryCostInput.getRuns());
				addReaction(manufacturingCost);
			}
		}

		var invention = blueprint.getActivities().get("invention");
		if (invention != null && invention.getProducts() != null) {
			for (Map.Entry<Long, BlueprintMaterial> entry :
					invention.getProducts().entrySet()) {
				var productType = refData.getType(entry.getValue().getTypeId());
				if (productType == null) {
					log.warn(
							"Blueprint {} invention product type {} not found in ref data, skipping",
							blueprint.getBlueprintTypeId(),
							entry.getValue().getTypeId());
					continue;
				}
				var inventionCost = calculateInvention(productType, blueprint, industryCostInput.getRuns());
				if (inventionCost != null) {
					addInvention(inventionCost);
				}
			}
		}

		var copying = blueprint.getActivities().get("copying");
		if (copying != null) {
			var copyingCost = calculateCopying(blueprint, industryCostInput.getRuns());
			addCopying(copyingCost);
		}

		return cost.build();
	}

	private ProductionCost calculateProduction(
			String activity, InventoryType productType, Blueprint blueprint, int runs, Integer me, Integer te) {
		var isBlueprint = Optional.ofNullable(productType.getBlueprint()).orElse(false);
		if (isBlueprint) {
			throw new IllegalStateException("productType is a blueprint");
		}
		var manufacturingCost = manufactureCalculatorProvider
				.get()
				.setActivity(activity)
				.setIndustryCostInput(industryCostInput)
				.setBlueprint(blueprint)
				.setProductType(productType)
				.setRuns(runs)
				.setMe(Optional.ofNullable(me).orElse(MAX_ME))
				.setTe(Optional.ofNullable(te).orElse(MAX_TE))
				.setStructure(structure)
				.setRigs(rigs)
				.calc();
		return manufacturingCost;
	}

	private ProductionCost calculateManufacturing(
			InventoryType productType, Blueprint blueprint, int runs, Integer me, Integer te) {
		return calculateProduction("manufacturing", productType, blueprint, runs, me, te);
	}

	private ProductionCost calculateManufacturing() {
		return calculateProduction(
				"manufacturing",
				productType,
				blueprint,
				industryCostInput.getRuns(),
				industryCostInput.getMe(),
				industryCostInput.getTe());
	}

	private ProductionCost calculateManufacturing(int me, int te) {
		return calculateProduction("manufacturing", productType, blueprint, industryCostInput.getRuns(), me, te);
	}

	private ProductionCost calculateReaction() {
		return calculateReaction(productType, blueprint, industryCostInput.getRuns());
	}

	private ProductionCost calculateReaction(InventoryType productType, Blueprint blueprint, int runs) {
		return calculateProduction("reaction", productType, blueprint, runs, 0, 0);
	}

	private InventionCost calculateInvention() {
		return calculateInvention(productType, blueprint, industryCostInput.getRuns());
	}

	private InventionCost calculateInvention(InventoryType productType, Blueprint blueprint, int runs) {
		if (!Optional.ofNullable(productType.getBlueprint()).orElse(false)) {
			throw new IllegalStateException("productType is not a blueprint");
		}
		try {
			return inventionCalculatorProvider
					.get()
					.setIndustryCostInput(industryCostInput)
					.setProductType(productType)
					.setRuns(runs)
					.setBlueprint(blueprint)
					.setDecryptor(decryptor)
					.setStructure(structure)
					.setRigs(rigs)
					.calc();
		} catch (Exception e) {
			throw new RuntimeException(
					String.format(
							"Error calculating invention cost for blueprint %s and product %s",
							blueprint.getBlueprintTypeId(), productType.getTypeId()),
					e);
		}
	}

	private InventionCost calculateInventionForManufacturing(ProductionCost productionCost) {
		var productBlueprintTypeId = productionCost.getBlueprintId();
		var productBlueprintType = refData.getType(productBlueprintTypeId);
		var sourceBlueprint = Optional.ofNullable(productBlueprintType)
				.flatMap(v -> Optional.ofNullable(v.getProducedByBlueprints()))
				.stream()
				.flatMap(v -> v.values().stream())
				.filter(v -> v.getBlueprintActivity().equals("invention"))
				.findFirst()
				.map(v -> refData.getBlueprint(v.getBlueprintTypeId()));
		if (sourceBlueprint.isEmpty()) {
			return null;
		}
		var inventionCost =
				calculateInvention(productBlueprintType, sourceBlueprint.get(), (int) (productionCost.getRuns() * 10));
		if (inventionCost == null) {
			return null;
		}
		var factor = productionCost.getRuns() / inventionCost.getExpectedRuns();
		inventionCost = inventionCost.multiply(factor);
		return inventionCost;
	}

	private CopyingCost calculateCopying() {
		return calculateCopying(blueprint, industryCostInput.getRuns());
	}

	private CopyingCost calculateCopyingForInvention(InventionCost inventionCost) {
		var inventingBlueprint = refData.getBlueprint(inventionCost.getBlueprintId());
		return calculateCopying(inventingBlueprint, inventionCost.getRuns());
	}

	private CopyingCost calculateCopying(Blueprint blueprint, double runs) {
		int ceilRuns = (int) Math.ceil(runs);
		double factor = runs / ceilRuns;
		var copyingCost = copyingCalculatorProvider
				.get()
				.setIndustryCostInput(industryCostInput)
				.setBlueprint(blueprint)
				.setRuns(ceilRuns)
				.setStructure(structure)
				.setRigs(rigs)
				.calc();
		if (copyingCost == null) {
			return null;
		}
		if (factor != 1.0) {
			copyingCost = copyingCost.multiply(factor);
		}
		return copyingCost;
	}

	public void addManufacturing(ProductionCost productionCost) {
		cost.manufacturing(String.valueOf(productionCost.getProductId()), productionCost);
	}

	private void addReaction(ProductionCost reactionCost) {
		cost.reaction(String.valueOf(reactionCost.getProductId()), reactionCost);
	}

	public void addInvention(InventionCost inventionCost) {
		cost.invention(String.valueOf(inventionCost.getProductId()), inventionCost);
	}

	public void addCopying(CopyingCost copyingCost) {
		if (copyingCost != null) {
			cost.copying(String.valueOf(copyingCost.getProductId()), copyingCost);
		}
	}
}
