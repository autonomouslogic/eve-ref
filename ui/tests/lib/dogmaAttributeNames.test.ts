import {describe, expect, it} from "vitest";
import {attributeDisplayName} from "../../lib/dogmaAttributeNames";

describe("attributeDisplayName", () => {
	it("uses the localised display name when there is one", () => {
		const attribute = {name: "fighterAbilityMissilesResistanceID", displayName: {en: "Missile Resistance"}};
		expect(attributeDisplayName(attribute, "en")).toEqual("Missile Resistance");
	});

	it("falls back to the attribute name when the display name is missing", () => {
		const attribute = {name: "fighterAbilityMissilesResistanceID"};
		expect(attributeDisplayName(attribute, "en")).toEqual("fighterAbilityMissilesResistanceID");
	});

	it("falls back to the attribute name when there is no translation for the locale", () => {
		const attribute = {name: "fighterAbilityMissilesResistanceID", displayName: {de: "Raketenresistenz"}};
		expect(attributeDisplayName(attribute, "en")).toEqual("fighterAbilityMissilesResistanceID");
	});

	it("returns undefined when the attribute has no name at all", () => {
		expect(attributeDisplayName({}, "en")).toBeUndefined();
	});
});
