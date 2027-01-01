export type DogmaLinkKind = "type" | "group" | "metaGroup";

const linkKindByAttributeId = new Map<number, DogmaLinkKind>([
	[1771, "type"], // constructionType
	[2792, "type"], // preFitServiceSlot0
	[5701, "type"], // preFitStructureCore
	[127, "type"], // ammoLoaded
	[629, "group"], // cargoGroup
	[1846, "group"], // cargoGroup2
	[1115, "group"], // decryptorID
	[1692, "metaGroup"], // metaGroupID
]);

export function dogmaLinkKind(attributeId: number | undefined): DogmaLinkKind | undefined {
	if (attributeId === undefined) {
		return undefined;
	}
	return linkKindByAttributeId.get(attributeId);
}
