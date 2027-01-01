import {describe, expect, it} from "vitest";
import {dogmaLinkKind} from "../../lib/dogmaLinks";

describe("dogmaLinkKind", () => {
	it.each([
		[1771, "type"], // constructionType
		[2792, "type"], // preFitServiceSlot0
		[5701, "type"], // preFitStructureCore
		[127, "type"], // ammoLoaded
		[629, "group"], // cargoGroup
		[1846, "group"], // cargoGroup2
		[1115, "group"], // decryptorID
		[1692, "metaGroup"], // metaGroupID
	])("links attribute %i as %s", (attributeId: number, expected: string) => {
		expect(dogmaLinkKind(attributeId)).toEqual(expected);
	});

	it.each([
		[4],
		[2759],
	])("does not link attribute %i", (attributeId: number) => {
		expect(dogmaLinkKind(attributeId)).toBeUndefined();
	});

	it("returns undefined without an attribute ID", () => {
		expect(dogmaLinkKind(undefined)).toBeUndefined();
	});
});
