import {describe, expect, it} from "vitest";
import {buffDisplay, buffSlots, burstModuleDisplay, burstModuleStrength} from "../../lib/commandBurstUtils";

function attrs(values: {[id: number]: number}): {[key: string]: {attributeId: number, value: number}} {
	const result: {[key: string]: {attributeId: number, value: number}} = {};
	for (const id in values) {
		result[id] = {attributeId: parseInt(id), value: values[id]};
	}
	return result;
}

describe("buffSlots", () => {
	it("uses the multiplier as the strength on charges", () => {
		const slots = buffSlots(attrs({2468: 11, 2596: -8, 2470: 0, 2597: 0}));
		expect(slots).toEqual([{dbuffId: 11, strength: -8, attributeIds: [2468, 2596, 2469]}]);
	});

	it("uses the value as the strength on generators", () => {
		const slots = buffSlots(attrs({2468: 39, 2469: -30, 2470: 40, 2471: -10}));
		expect(slots).toEqual([
			{dbuffId: 39, strength: -30, attributeIds: [2468, 2596, 2469]},
			{dbuffId: 40, strength: -10, attributeIds: [2470, 2597, 2471]},
		]);
	});

	it("skips slots with ID 0", () => {
		expect(buffSlots(attrs({2468: 0, 2469: 5, 2536: 0}))).toEqual([]);
	});

	it("reads all four slots", () => {
		const slots = buffSlots(attrs({2468: 1, 2596: 1, 2470: 2, 2597: 2, 2472: 3, 2598: 3, 2536: 4, 2599: 4}));
		expect(slots.map((s) => s.dbuffId)).toEqual([1, 2, 3, 4]);
	});
});

describe("burstModuleStrength", () => {
	it("returns the value when no slot has an ID", () => {
		expect(burstModuleStrength(attrs({2469: 1.25, 2471: 1.25}))).toBe(1.25);
	});

	it("returns undefined when the module has no value", () => {
		expect(burstModuleStrength(attrs({}))).toBeUndefined();
	});
});

describe("burstModuleDisplay", () => {
	it("formats the strength as a multiplier", () => {
		expect(burstModuleDisplay(1.25)).toEqual({label: "Strength", format: "multiplier", value: 1.25});
	});
});

describe("buffDisplay", () => {
	const name = {en: "Shield Resistance Bonus"};

	it.each([
		["PostPercent", "ShowNormal", -8, "percent", -8],
		["PostPercent", "ShowInverted", -8, "percent", 8],
		["ModAdd", "ShowNormal", 8, "signed", 8],
		["PreAssignment", "ShowNormal", 2, "plain", 2],
		["PostMul", "ShowNormal", 1.5, "plain", 1.5],
	])("formats %s with %s and value %f as %s", (operation, show, strength, format, value) => {
		const display = buffDisplay({dbuffId: 1, operationName: operation, showOutputValueInUi: show, displayName: name}, strength);
		expect(display).toEqual({label: "Shield Resistance Bonus", format, value});
	});

	it("hides the value for Hide", () => {
		const display = buffDisplay(
			{dbuffId: 2474, operationName: "PostAssignment", showOutputValueInUi: "Hide", displayName: {en: "Enhanced Mining Surveyor"}},
			2,
		);
		expect(display).toEqual({label: "Enhanced Mining Surveyor", format: "none", value: 2});
	});

	it("falls back to the developer description without a display name", () => {
		const display = buffDisplay(
			{dbuffId: 5, operationName: "PostPercent", showOutputValueInUi: "ShowNormal", developerDescription: "Dev text"},
			3,
		);
		expect(display.label).toBe("Dev text");
	});
});
