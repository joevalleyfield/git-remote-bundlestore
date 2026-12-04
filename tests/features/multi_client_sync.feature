Feature: Multi-Client Concurrent Push and Fetch over Cloud Bundlestore
  As Git users sharing a folder on cloud storage
  We want to push and fetch repository commits without central servers or file locking
  So that our work is preserved without corruption even under concurrent pushes

  Scenario: Initial push and remote fetch across two clients
    Given a shared cloud store at "cloud.bundlestore"
    And Client A initializes a local repository with an initial commit on "main"
    When Client A pushes branch "main" to the cloud store
    And Client B initializes an empty repository with the cloud store as remote
    And Client B fetches from the cloud store
    Then Client B has the exact commit from Client A on "main"

  Scenario: Sequential back-and-forth collaboration across clients
    Given Client A and Client B synchronized on branch "main" via "cloud.bundlestore"
    When Client A commits and pushes "Commit A2" to "main"
    And Client B fetches and fast-forwards "main"
    And Client B commits and pushes "Commit B2" to "main"
    And Client A fetches and fast-forwards "main"
    Then Client A and Client B have identical history on "main"

  Scenario: Concurrent divergent pushes from identical base
    Given Client A and Client B synchronized at a base commit on branch "main"
    When Client A commits "A-divergent" and pushes to "main"
    And Client B commits "B-divergent" without fetching and pushes to "main"
    Then both bundles exist in "cloud.bundlestore" incoming folder
    And the cloud store references include "main" and a diverged ref for Client B
    When Client A fetches all branches from the cloud store
    Then Client A can merge the diverged branch cleanly into "main"

  Scenario: Multi-branch collaboration
    Given Client A and Client B synchronized on branch "main" via "cloud.bundlestore"
    When Client A creates and pushes a new branch "feature-alpha"
    And Client B fetches from the cloud store
    Then Client B can check out "feature-alpha" with all commits from Client A

  Scenario: Colliding disconnected root histories on the same branch
    Given a shared cloud store at "cloud.bundlestore"
    And Client A initializes a local repository with an initial commit on "main"
    And Client B initializes an independent repository with its own initial commit on "main"
    When Client A pushes branch "main" to the cloud store
    And Client B pushes its independent "main" without fetching
    Then the cloud store references include "main" and a diverged ref for Client B
    When Client A fetches all branches from the cloud store
    Then Client A can merge the unrelated diverged root cleanly into "main"
