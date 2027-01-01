import {describe, expect, it} from "vitest";
import {dogmaDisplayOverride} from "../../lib/dogmaDisplayOverrides";
import {MODIFIER_REAL_PERCENT, SECOND} from "../../lib/unitConstants";

describe("dogmaDisplayOverride", () => {
	it("treats wormholeMaxStableTime as minutes", () => {
		expect(dogmaDisplayOverride(1382, 960)).toEqual({unitId: SECOND, scale: 60});
	});

	it.each([1640, 1641])("shows attribute %i as a plain number", (attributeId: number) => {
		expect(dogmaDisplayOverride(attributeId, 7200)).toEqual({plainNumber: true});
	});

	it("shows negative maxVelocityModifier as a real percent", () => {
		expect(dogmaDisplayOverride(306, -50)?.unitId).toEqual(MODIFIER_REAL_PERCENT);
	});

	it("keeps the SDE unit for positive maxVelocityModifier", () => {
		expect(dogmaDisplayOverride(306, 0.8)).toBeUndefined();
	});

	it("returns undefined for other attributes", () => {
		expect(dogmaDisplayOverride(4, 1)).toBeUndefined();
	});

	it("returns undefined without an attribute ID", () => {
		expect(dogmaDisplayOverride(undefined, 1)).toBeUndefined();
	});
});
