import {describe, expect, it} from "vitest";
import {combinedWarpSpeed} from "../../lib/warpSpeedUtils";

describe("combinedWarpSpeed", () => {
	it("multiplies base warp speed by the warp speed multiplier", () => {
		const dogma = {"1281": {attributeId: 1281, value: 1}, "600": {attributeId: 600, value: 5}};
		expect(combinedWarpSpeed(dogma)).toBe(5);
	});

	it("returns undefined when only the multiplier is present", () => {
		const dogma = {"600": {attributeId: 600, value: 5}};
		expect(combinedWarpSpeed(dogma)).toBeUndefined();
	});

	it("returns undefined when only the base warp speed is present", () => {
		const dogma = {"1281": {attributeId: 1281, value: 1}};
		expect(combinedWarpSpeed(dogma)).toBeUndefined();
	});

	it("returns undefined when there are no dogma attributes", () => {
		expect(combinedWarpSpeed(undefined)).toBeUndefined();
	});
});
