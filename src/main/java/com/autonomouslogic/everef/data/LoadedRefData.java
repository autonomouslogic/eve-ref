package com.autonomouslogic.everef.data;

import com.autonomouslogic.everef.mvstore.MVStoreUtil;
import com.autonomouslogic.everef.refdata.AgentType;
import com.autonomouslogic.everef.refdata.AsteroidBelt;
import com.autonomouslogic.everef.refdata.Blueprint;
import com.autonomouslogic.everef.refdata.Constellation;
import com.autonomouslogic.everef.refdata.Dbuff;
import com.autonomouslogic.everef.refdata.DogmaAttribute;
import com.autonomouslogic.everef.refdata.DogmaEffect;
import com.autonomouslogic.everef.refdata.Icon;
import com.autonomouslogic.everef.refdata.InventoryCategory;
import com.autonomouslogic.everef.refdata.InventoryGroup;
import com.autonomouslogic.everef.refdata.InventoryType;
import com.autonomouslogic.everef.refdata.MarketGroup;
import com.autonomouslogic.everef.refdata.MetaGroup;
import com.autonomouslogic.everef.refdata.Moon;
import com.autonomouslogic.everef.refdata.Mutaplasmid;
import com.autonomouslogic.everef.refdata.NpcCharacter;
import com.autonomouslogic.everef.refdata.NpcCorporation;
import com.autonomouslogic.everef.refdata.NpcCorporationDivision;
import com.autonomouslogic.everef.refdata.NpcStation;
import com.autonomouslogic.everef.refdata.Planet;
import com.autonomouslogic.everef.refdata.Region;
import com.autonomouslogic.everef.refdata.Schematic;
import com.autonomouslogic.everef.refdata.Skill;
import com.autonomouslogic.everef.refdata.SolarSystem;
import com.autonomouslogic.everef.refdata.Star;
import com.autonomouslogic.everef.refdata.Stargate;
import com.autonomouslogic.everef.refdata.StationOperation;
import com.autonomouslogic.everef.refdata.StationService;
import com.autonomouslogic.everef.refdata.Unit;
import jakarta.inject.Inject;
import java.io.File;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.locks.ReentrantReadWriteLock;
import java.util.function.Function;
import java.util.stream.Stream;
import lombok.SneakyThrows;
import lombok.extern.log4j.Log4j2;
import org.apache.commons.lang3.tuple.Pair;
import org.h2.mvstore.MVStore;
import tools.jackson.databind.json.JsonMapper;

@Log4j2
public class LoadedRefData {
	@Inject
	protected JsonMapper jsonMapper;

	private final MVStore mvStore;
	private final ReentrantReadWriteLock lock = new ReentrantReadWriteLock();
	private volatile boolean closed = false;

	private final Map<Long, byte[]> categories;
	private final Map<Long, byte[]> groups;
	private final Map<Long, byte[]> marketGroups;
	private final Map<Long, byte[]> types;
	private final Map<Long, byte[]> dogmaAttributes;
	private final Map<Long, byte[]> dogmaEffects;
	private final Map<Long, byte[]> metaGroups;
	private final Map<Long, byte[]> dbuffs;
	private final Map<Long, byte[]> mutaplasmids;
	private final Map<Long, byte[]> skills;
	private final Map<Long, byte[]> units;
	private final Map<Long, byte[]> blueprints;
	private final Map<Long, byte[]> icons;
	private final Map<Long, byte[]> regions;
	private final Map<Long, byte[]> constellations;
	private final Map<Long, byte[]> solarSystems;
	private final Map<Long, byte[]> planets;
	private final Map<Long, byte[]> schematics;
	private final Map<Long, byte[]> agentTypes;
	private final Map<Long, byte[]> npcCorporationDivisions;
	private final Map<Long, byte[]> npcCorporations;
	private final Map<Long, byte[]> npcCharacters;
	private final Map<Long, byte[]> asteroidBelts;
	private final Map<Long, byte[]> moons;
	private final Map<Long, byte[]> stars;
	private final Map<Long, byte[]> stargates;
	private final Map<Long, byte[]> npcStations;
	private final Map<Long, byte[]> stationOperations;
	private final Map<Long, byte[]> stationServices;

	@Inject
	protected LoadedRefData(MVStoreUtil mvStoreUtil) {
		this(mvStoreUtil.createTempStore("ref-data"));
		mvStore.setCacheSize(8 * 1024);
	}

	LoadedRefData(MVStore mvStore) {
		this.mvStore = mvStore;
		categories = mvStore.openMap("categories");
		groups = mvStore.openMap("groups");
		marketGroups = mvStore.openMap("marketGroups");
		types = mvStore.openMap("types");
		dogmaAttributes = mvStore.openMap("dogmaAttributes");
		dogmaEffects = mvStore.openMap("dogmaEffects");
		metaGroups = mvStore.openMap("metaGroups");
		dbuffs = mvStore.openMap("dbuffs");
		mutaplasmids = mvStore.openMap("mutaplasmids");
		skills = mvStore.openMap("skills");
		units = mvStore.openMap("units");
		blueprints = mvStore.openMap("blueprints");
		icons = mvStore.openMap("icons");
		regions = mvStore.openMap("regions");
		constellations = mvStore.openMap("constellations");
		solarSystems = mvStore.openMap("solarSystems");
		planets = mvStore.openMap("planets");
		schematics = mvStore.openMap("schematics");
		agentTypes = mvStore.openMap("agentTypes");
		npcCorporationDivisions = mvStore.openMap("npcCorporationDivisions");
		npcCorporations = mvStore.openMap("npcCorporations");
		npcCharacters = mvStore.openMap("npcCharacters");
		asteroidBelts = mvStore.openMap("asteroidBelts");
		moons = mvStore.openMap("moons");
		stars = mvStore.openMap("stars");
		stargates = mvStore.openMap("stargates");
		npcStations = mvStore.openMap("npcStations");
		stationOperations = mvStore.openMap("stationOperations");
		stationServices = mvStore.openMap("stationServices");
	}

	// === wrapper

	private <T> T get(long id, Map<Long, byte[]> map, Class<T> clazz) {
		lock.readLock().lock();
		try {
			if (closed) return null;
			return Optional.ofNullable(map.get(id))
					.map(bytes -> parse(bytes, clazz))
					.orElse(null);
		} finally {
			lock.readLock().unlock();
		}
	}

	@SneakyThrows
	private void put(long id, Object item, Map<Long, byte[]> map) {
		map.put(id, jsonMapper.writeValueAsBytes(item));
	}

	private <T> Stream<Pair<Long, T>> stream(Map<Long, byte[]> map, Function<Long, T> getter) {
		return map.keySet().stream().map(id -> Pair.of(id, getter.apply(id)));
	}

	// === gets

	public InventoryCategory getCategory(long id) {
		return get(id, categories, InventoryCategory.class);
	}

	public InventoryGroup getGroup(long id) {
		return get(id, groups, InventoryGroup.class);
	}

	public MarketGroup getMarketGroup(long id) {
		return get(id, marketGroups, MarketGroup.class);
	}

	public InventoryType getType(long id) {
		return get(id, types, InventoryType.class);
	}

	public DogmaAttribute getDogmaAttribute(long id) {
		return get(id, dogmaAttributes, DogmaAttribute.class);
	}

	public DogmaEffect getDogmaEffect(long id) {
		return get(id, dogmaEffects, DogmaEffect.class);
	}

	public MetaGroup getMetaGroup(long id) {
		return get(id, metaGroups, MetaGroup.class);
	}

	public Dbuff getDbuff(long id) {
		return get(id, dbuffs, Dbuff.class);
	}

	public Mutaplasmid getMutaplasmid(long id) {
		return get(id, mutaplasmids, Mutaplasmid.class);
	}

	public Skill getSkill(long id) {
		return get(id, skills, Skill.class);
	}

	public Unit getUnit(long id) {
		return get(id, units, Unit.class);
	}

	public Blueprint getBlueprint(long id) {
		return get(id, blueprints, Blueprint.class);
	}

	public Icon getIcon(long id) {
		return get(id, icons, Icon.class);
	}

	public Region getRegion(long id) {
		return get(id, regions, Region.class);
	}

	public Constellation getConstellation(long id) {
		return get(id, constellations, Constellation.class);
	}

	public SolarSystem getSolarSystem(long id) {
		return get(id, solarSystems, SolarSystem.class);
	}

	public Planet getPlanet(long id) {
		return get(id, planets, Planet.class);
	}

	public Schematic getSchematic(long id) {
		return get(id, schematics, Schematic.class);
	}

	public AgentType getAgentType(long id) {
		return get(id, agentTypes, AgentType.class);
	}

	public NpcCorporationDivision getNpcCorporationDivision(long id) {
		return get(id, npcCorporationDivisions, NpcCorporationDivision.class);
	}

	public NpcCorporation getNpcCorporation(long id) {
		return get(id, npcCorporations, NpcCorporation.class);
	}

	public NpcCharacter getNpcCharacter(long id) {
		return get(id, npcCharacters, NpcCharacter.class);
	}

	public AsteroidBelt getAsteroidBelt(long id) {
		return get(id, asteroidBelts, AsteroidBelt.class);
	}

	public Moon getMoon(long id) {
		return get(id, moons, Moon.class);
	}

	public Star getStar(long id) {
		return get(id, stars, Star.class);
	}

	public Stargate getStargate(long id) {
		return get(id, stargates, Stargate.class);
	}

	public NpcStation getNpcStation(long id) {
		return get(id, npcStations, NpcStation.class);
	}

	public StationOperation getStationOperation(long id) {
		return get(id, stationOperations, StationOperation.class);
	}

	public StationService getStationService(long id) {
		return get(id, stationServices, StationService.class);
	}

	// === puts

	public void putCategory(long id, InventoryCategory item) {
		put(id, item, categories);
	}

	public void putGroup(long id, InventoryGroup item) {
		put(id, item, groups);
	}

	public void putMarketGroup(long id, MarketGroup item) {
		put(id, item, marketGroups);
	}

	public void putType(long id, InventoryType item) {
		put(id, item, types);
	}

	public void putDogmaAttribute(long id, DogmaAttribute item) {
		put(id, item, dogmaAttributes);
	}

	public void putDogmaEffect(long id, DogmaEffect item) {
		put(id, item, dogmaEffects);
	}

	public void putMetaGroup(long id, MetaGroup item) {
		put(id, item, metaGroups);
	}

	public void putDbuff(long id, Dbuff item) {
		put(id, item, dbuffs);
	}

	public void putMutaplasmid(long id, Mutaplasmid item) {
		put(id, item, mutaplasmids);
	}

	public void putSkill(long id, Skill item) {
		put(id, item, skills);
	}

	public void putUnit(long id, Unit item) {
		put(id, item, units);
	}

	public void putBlueprint(long id, Blueprint item) {
		put(id, item, blueprints);
	}

	public void putIcon(long id, Icon item) {
		put(id, item, icons);
	}

	public void putRegion(long id, Region item) {
		put(id, item, regions);
	}

	public void putConstellation(long id, Constellation item) {
		put(id, item, constellations);
	}

	public void putSolarSystem(long id, SolarSystem item) {
		put(id, item, solarSystems);
	}

	public void putPlanet(long id, Planet item) {
		put(id, item, planets);
	}

	public void putSchematic(long id, Schematic item) {
		put(id, item, schematics);
	}

	public void putAgentType(long id, AgentType item) {
		put(id, item, agentTypes);
	}

	public void putNpcCorporationDivision(long id, NpcCorporationDivision item) {
		put(id, item, npcCorporationDivisions);
	}

	public void putNpcCorporation(long id, NpcCorporation item) {
		put(id, item, npcCorporations);
	}

	public void putNpcCharacter(long id, NpcCharacter item) {
		put(id, item, npcCharacters);
	}

	public void putAsteroidBelt(long id, AsteroidBelt item) {
		put(id, item, asteroidBelts);
	}

	public void putMoon(long id, Moon item) {
		put(id, item, moons);
	}

	public void putStar(long id, Star item) {
		put(id, item, stars);
	}

	public void putStargate(long id, Stargate item) {
		put(id, item, stargates);
	}

	public void putNpcStation(long id, NpcStation item) {
		put(id, item, npcStations);
	}

	public void putStationOperation(long id, StationOperation item) {
		put(id, item, stationOperations);
	}

	public void putStationService(long id, StationService item) {
		put(id, item, stationServices);
	}

	// === streams

	public Stream<Pair<Long, InventoryCategory>> getAllCategories() {
		return stream(categories, this::getCategory);
	}

	public Stream<Pair<Long, InventoryGroup>> getAllGroups() {
		return stream(groups, this::getGroup);
	}

	public Stream<Pair<Long, MarketGroup>> getAllMarketGroups() {
		return stream(marketGroups, this::getMarketGroup);
	}

	public Stream<Pair<Long, InventoryType>> getAllTypes() {
		return stream(types, this::getType);
	}

	public Stream<Pair<Long, DogmaAttribute>> getAllDogmaAttributes() {
		return stream(dogmaAttributes, this::getDogmaAttribute);
	}

	public Stream<Pair<Long, DogmaEffect>> getAllDogmaEffects() {
		return stream(dogmaEffects, this::getDogmaEffect);
	}

	public Stream<Pair<Long, MetaGroup>> getAllMetaGroups() {
		return stream(metaGroups, this::getMetaGroup);
	}

	public Stream<Pair<Long, Dbuff>> getAllDbuffs() {
		return stream(dbuffs, this::getDbuff);
	}

	public Stream<Pair<Long, Mutaplasmid>> getAllMutaplasmids() {
		return stream(mutaplasmids, this::getMutaplasmid);
	}

	public Stream<Pair<Long, Skill>> getAllSkills() {
		return stream(skills, this::getSkill);
	}

	public Stream<Pair<Long, Unit>> getAllUnits() {
		return stream(units, this::getUnit);
	}

	public Stream<Pair<Long, Blueprint>> getAllBlueprints() {
		return stream(blueprints, this::getBlueprint);
	}

	public Stream<Pair<Long, Icon>> getAllIcons() {
		return stream(icons, this::getIcon);
	}

	public Stream<Pair<Long, Region>> getAllRegions() {
		return stream(regions, this::getRegion);
	}

	public Stream<Pair<Long, Constellation>> getAllConstellations() {
		return stream(constellations, this::getConstellation);
	}

	public Stream<Pair<Long, SolarSystem>> getAllSolarSystems() {
		return stream(solarSystems, this::getSolarSystem);
	}

	public Stream<Pair<Long, Planet>> getAllPlanets() {
		return stream(planets, this::getPlanet);
	}

	public Stream<Pair<Long, Schematic>> getAllSchematics() {
		return stream(schematics, this::getSchematic);
	}

	public Stream<Pair<Long, AgentType>> getAllAgentTypes() {
		return stream(agentTypes, this::getAgentType);
	}

	public Stream<Pair<Long, NpcCorporationDivision>> getAllNpcCorporationDivisions() {
		return stream(npcCorporationDivisions, this::getNpcCorporationDivision);
	}

	public Stream<Pair<Long, NpcCorporation>> getAllNpcCorporations() {
		return stream(npcCorporations, this::getNpcCorporation);
	}

	public Stream<Pair<Long, NpcCharacter>> getAllNpcCharacters() {
		return stream(npcCharacters, this::getNpcCharacter);
	}

	public Stream<Pair<Long, AsteroidBelt>> getAllAsteroidBelts() {
		return stream(asteroidBelts, this::getAsteroidBelt);
	}

	public Stream<Pair<Long, Moon>> getAllMoons() {
		return stream(moons, this::getMoon);
	}

	public Stream<Pair<Long, Star>> getAllStars() {
		return stream(stars, this::getStar);
	}

	public Stream<Pair<Long, Stargate>> getAllStargates() {
		return stream(stargates, this::getStargate);
	}

	public Stream<Pair<Long, NpcStation>> getAllNpcStations() {
		return stream(npcStations, this::getNpcStation);
	}

	public Stream<Pair<Long, StationOperation>> getAllStationOperations() {
		return stream(stationOperations, this::getStationOperation);
	}

	public Stream<Pair<Long, StationService>> getAllStationServices() {
		return stream(stationServices, this::getStationService);
	}

	// === util

	@SneakyThrows
	private <T> T parse(byte[] bytes, Class<T> clazz) {
		return jsonMapper.readValue(bytes, clazz);
	}

	public void close() {
		lock.writeLock().lock();
		try {
			closed = true;
			var filename = mvStore.getFileStore().getFileName();
			try {
				mvStore.closeImmediately();
			} catch (Exception e) {
				log.warn("Failed closing MVStore, ignoring", e);
			}
			try {
				new File(filename).delete();
			} catch (Exception e) {
				log.warn("Failed deleting MVStore file, ignoring", e);
			}
		} finally {
			lock.writeLock().unlock();
		}
	}

	/////////////////////////////////////////

	public Optional<DogmaAttribute> getDogmaAttribute(String name) {
		// @todo this exists in StoreHandlerHelper too
		return getAllDogmaAttributes()
				.map(p -> p.getRight())
				.filter(d -> d.getName() != null)
				.filter(d -> d.getName().equals(name))
				.findFirst();
	}
}
