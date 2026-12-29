# shuck: a fast shell script linter, formatter and language server. Not in
# nixpkgs yet, so it is built from source here.
{
  lib,
  rustPlatform,
  fetchFromGitHub,
  rust-jemalloc-sys,
}:
rustPlatform.buildRustPackage rec {
  pname = "shuck";
  version = "0.0.45";

  src = fetchFromGitHub {
    owner = "ewhauser";
    repo = "shuck";
    rev = "v${version}";
    hash = "sha256-xh5f9lnI3eICvcVXjeDZ3A1LrR2/lK4W9KddHIh1IvU=";
  };

  cargoHash = "sha256-liKoeJBB3GeSpj4T/ty++MmUoO0qEzbNPZb07UEzrfU=";

  # The test suite downloads shell script corpora over the network, which the
  # Nix build sandbox blocks.
  doCheck = false;

  # Link the system jemalloc instead of building the vendored one.
  buildInputs = [ rust-jemalloc-sys ];

  meta = {
    description = "A fast shell script linter, formatter, and language server, written in Rust";
    homepage = "https://github.com/ewhauser/shuck";
    license = lib.licenses.mit;
    mainProgram = "shuck";
  };
}
