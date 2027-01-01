const skillPointAttributeIds = new Set([419, 2459, 2461, 6214]);
const oneDecimalAttributeIds = new Set([1032, 1946]);
const WARP_SPEED_ADD_ATTRIBUTE_ID = 1950;

const enumLabelsByAttributeId = new Map<number, Record<number, string>>([
	[2761, {0: "Tranquil", 1: "Calm", 2: "Agitated", 3: "Fierce", 4: "Raging", 5: "Chaotic", 6: "Cataclysmic"}],
	[2270, {0: "None", 1: "Anti-Fighter", 2: "General", 3: "Ewar", 4: "Torpedo Bomber", 5: "AoE Bomber"}],
	[2429, {1: "Beam", 2: "Slash", 3: "Cone", 4: "Sphere"}],
	[2581, {0: "Nullsec", 1: "Lowsec", 2: "Highsec"}],
	[1381, {
		1: "Class 1", 2: "Class 2", 3: "Class 3", 4: "Class 4", 5: "Class 5", 6: "Class 6",
		7: "High-sec", 8: "Low-sec", 9: "Null-sec", 12: "Thera", 13: "Shattered", 14: "Sentinel",
		15: "Barbican", 16: "Vidette", 17: "Conflux", 18: "Redoubt", 25: "Pochven"
	}],
]);

const integerFormat = new Intl.NumberFormat("en-US", {maximumFractionDigits: 0});
const signedFormat = new Intl.NumberFormat("en-US", {maximumFractionDigits: 5, signDisplay: "exceptZero"});

export function formatDogmaValue(attributeId: number | undefined, value: number): string | undefined {
	if (attributeId === undefined) {
		return undefined;
	}
	if (skillPointAttributeIds.has(attributeId)) {
		return `${integerFormat.format(value)} SP`;
	}
	if (oneDecimalAttributeIds.has(attributeId)) {
		return value.toFixed(1);
	}
	if (attributeId === WARP_SPEED_ADD_ATTRIBUTE_ID) {
		return `${signedFormat.format(value)} AU/s`;
	}
	return enumLabelsByAttributeId.get(attributeId)?.[value];
}
