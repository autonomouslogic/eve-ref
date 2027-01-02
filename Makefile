EVE_REF_VERSION = $(shell cat $(VERSION_FILE))
DOCKER_TAG_BASE = autonomouslogic/eve-ref
DOCKER_TAG = $(DOCKER_TAG_BASE):$(EVE_REF_VERSION)
DOCKER_TAG_LATEST = $(DOCKER_TAG_BASE):latest

GIT_VERSION_FILE = build/git-version
VERSION_FILE = build/version
JOOQ = database/build/generated-src/jooq/main/com/autonomouslogic/everef/db/schema/Public.java
DIST = build/distributions/eve-ref.tar
NODE_MODULES = ui/node_modules/.package-lock.json
UI_BUILD = ui/.output/nitro.json

# Specs and UI API clients are committed, and Git does not preserve modification times.
# Stamps in build/ track them instead, so a fresh clone always regenerates them.
SPECS_STAMP = build/specs.stamp
UI_API_STAMP = build/ui-api.stamp

GRADLE_FILES = build.gradle database/build.gradle settings.gradle gradle.properties lombok.config

# Directories are included because their modification time changes when a file is deleted.
JAVA_SOURCES := $(shell find src/main database/src) $(GRADLE_FILES)
SPEC_FILES := $(wildcard spec/*)
UI_SOURCES := $(shell find ui -mindepth 1 \( -name node_modules -o -name .nuxt -o -name .nitro -o -name .cache \
	-o -name .output -o -name dist -o -path ui/tests \) -prune -o -print)

.DELETE_ON_ERROR:

.PHONY: init
init: init-ui ## Install all dependencies

.PHONY: init-ui
init-ui: $(NODE_MODULES) ## Install UI dependencies

$(NODE_MODULES): ui/package.json ui/package-lock.json
ifeq ($(GITHUB_ACTIONS), true)
	cd ui ; npm install
else
	docker run -it --rm \
		-u $(shell id -u):$(shell id -g) \
		-v ./ui:/app \
		-w /app \
		node:24 \
		bash -c "npm install"
endif
	touch $@

.PHONY: openapi-ui
openapi-ui: $(UI_API_STAMP) ## Generate the UI API clients from the specs

$(UI_API_STAMP): $(SPECS_STAMP) $(SPEC_FILES) ui/openapitools.json | $(NODE_MODULES)
	cd ui ; npm run generate-api
	touch $@

.PHONY: dev-ui
dev-ui: specs init-ui ## Run the UI dev server on port 3000
	docker run -it --rm \
		-u $(shell id -u):$(shell id -g) \
		-v ./ui:/app \
		-w /app \
		-p 3000:3000 \
		node:24 \
		bash -c "npm run dev"

.PHONY: build-ui
build-ui: $(UI_BUILD) ## Build the UI for production

$(UI_BUILD): $(UI_SOURCES) $(NODE_MODULES)
ifeq ($(GITHUB_ACTIONS), true)
	cd ui ; npm run build
else
	docker run -it --rm \
		-u $(shell id -u):$(shell id -g) \
		-v ./ui:/app \
		-w /app \
		node:24 \
		bash -c "npm run build"
endif

.PHONY: dist
dist: $(DIST) ## Build the distribution tar

$(DIST): $(JAVA_SOURCES) $(SPEC_FILES) $(GIT_VERSION_FILE)
ifeq ($(GITHUB_ACTIONS), true)
	$(MAKE) generate-database
	./gradlew distTar --stacktrace
else
	docker run --rm \
		-u $(shell id -u):$(shell id -g) \
		-e GRADLE_USER_HOME=/gradle-home \
		-v $(HOME)/.gradle:/gradle-home \
		-v ./:/app \
		-w /app \
		eclipse-temurin:25.0.5.1_2-jdk \
		bash -c "./gradlew database:compileJava && ./gradlew database:generateJooq distTar --stacktrace"
endif
	touch $@

.PHONY: test-java
test-java: generate-database ## Run the Java tests
	./gradlew test --stacktrace

.PHONY: test-ui
test-ui: ## Run the UI tests
	cd ui ; npm run test

.PHONY: test-deep-archive
test-deep-archive: ## Run the Deep Archive script tests
ifeq ($(shell command -v python3),)
	docker run --rm \
		-u $(shell id -u):$(shell id -g) \
		-e PYTHONDONTWRITEBYTECODE=1 \
		-v ./scripts/deep-archive:/app \
		-w /app \
		python:3.12-slim \
		python -m unittest discover -s tests -v
else
	cd scripts/deep-archive ; PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
endif

.PHONY: test
test: test-java test-ui ## Run the Java and UI tests

.PHONY: lint
lint: ## Check Java and UI code style
	./gradlew spotlessCheck --stacktrace
	cd ui ; npm run lint

.PHONY: format
format: ## Format Java and UI code
	./gradlew spotlessApply --stacktrace
	cd ui ; npm run format

.PHONY: specs
specs: $(SPECS_STAMP) $(UI_API_STAMP) ## Generate the OpenAPI specs and the UI API clients

$(SPECS_STAMP): $(JAVA_SOURCES) | $(JOOQ)
	./gradlew refDataSpec --stacktrace
	./gradlew apiSpec --stacktrace
	touch $@

.PHONY: docker
docker: $(DIST) $(VERSION_FILE) ## Build the Docker image
	docker build \
		-f docker/Dockerfile \
		--tag $(DOCKER_TAG) \
		--tag $(DOCKER_TAG_LATEST) \
		--build-arg "EVE_REF_VERSION=$(EVE_REF_VERSION)" \
		.

.PHONY: docker-push
docker-push: docker ## Build and push the Docker image with version and latest tags
	docker push $(DOCKER_TAG)
	docker push $(DOCKER_TAG_LATEST)

.PHONY: docker-push-dev
docker-push-dev: docker ## Build and push the Docker image with the version tag only
	docker push $(DOCKER_TAG)

.PHONY: docker-placeholder
docker-placeholder: docker ## Build the Docker image and run the placeholder command
	docker run --rm $(DOCKER_TAG) placeholder

.PHONY: docker-data-index
docker-data-index: docker ## Build the Docker image and run data-index with local.env
	docker run --rm --env-file local.env $(DOCKER_TAG) data-index

.PHONY: clean
clean: ## Delete Java and UI build output
	./gradlew clean --stacktrace
	rm -R ui/.nuxt || true
	rm -R ui/.nitro || true
	rm -R ui/.cache || true
	rm -R ui/.output || true
	rm -R ui/.env || true
	rm -R ui/dist || true
	rm -f $(NODE_MODULES)

.PHONY: version
version: $(VERSION_FILE) ## Print the project version
	@cat $<

$(VERSION_FILE): $(GIT_VERSION_FILE) $(GRADLE_FILES)
	./gradlew properties | sed -n 's/^version: //p' | grep . > $@

# Always runs, but only changes the file when the commit or tag changes.
$(GIT_VERSION_FILE): FORCE
	@mkdir -p $(@D)
	@git describe --tags --always | cmp -s - $@ || git describe --tags --always > $@

.PHONY: FORCE
FORCE:

.PHONY: renovate-validate
renovate-validate: ## Validate the Renovate config
	npm install renovate
	node node_modules/renovate/dist/config-validator.js

.PHONY: dev-docs
dev-docs: ## Run the docs dev server
	cd docs ; npm run dev

.PHONY: update-esi-swagger
update-esi-swagger: ## Download the latest ESI swagger spec
	curl -s https://esi.evetech.net/latest/swagger.json | jq . > spec/esi-swagger.json

.PHONY: generate-database
generate-database: $(JOOQ) ## Generate the jOOQ classes from the migrations

$(JOOQ): $(shell find database/src) $(GRADLE_FILES)
	./gradlew database:compileJava
	./gradlew database:generateJooq
	touch $@

.PHONY: postgres-start
postgres-start: ## Start a local Postgres container
	docker run -d --rm \
		--name eve-ref-postgres \
		-p 5432:5432 \
		-e POSTGRES_DB=everef \
		-e POSTGRES_USER=everef \
		-e POSTGRES_PASSWORD=password1 \
		postgres:15

.PHONY: postgres-stop
postgres-stop: ## Stop the local Postgres container
	docker stop eve-ref-postgres

.PHONY: postgres-migrate-test
postgres-migrate-test: ## Run the migrations against a temporary local Postgres
	make postgres-start
	./gradlew postgresMigrate
	make postgres-stop

.PHONY: import-test-resources
import-test-resources: generate-database ## Regenerate the reference data test resources
	./gradlew importTestResources --stacktrace

.PHONY: import-industry-resources
import-industry-resources: generate-database ## Regenerate the industry constant CSV files
	./gradlew importIndustryResources --stacktrace

.PHONY: verify-ref-data-models
verify-ref-data-models: generate-database ## Check that the models can parse the published reference data
	./gradlew verifyRefDataModels --stacktrace

.PHONY: help
help: ## List all targets with a short description
	@awk -F ':.*## ' '/^[a-z-]+:.*## / { printf "%-26s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)
