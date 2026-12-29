{
  description = "dataclean dev environment";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { nixpkgs, ... }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];

      forAllSystems = nixpkgs.lib.genAttrs systems;
    in
    {
      devShells = forAllSystems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          default = pkgs.mkShell {
            # Tools find their configs in .config/ through these, so editors
            # started from this shell use them too. The rest take a flag in
            # Taskfile.yml.
            shellHook = ''
              export BIOME_CONFIG_PATH="$PWD/.config/biome.jsonc"
              export HK_FILE="$PWD/.config/hk.pkl"
              export TAPLO_CONFIG="$PWD/.config/taplo.toml"
              export TY_CONFIG_FILE="$PWD/.config/ty.toml"
            '';

            packages = with pkgs; [
              act # github actions local runner
              biome # json linter and formatter
              deadnix # nix dead code analyzer
              gh
              git
              go-task # task runner
              hk # git hook manager
              jdk17 # pyspark runtime
              nil # nix lsp
              nixfmt # nix formatter
              pkl # hk config language
              (callPackage ./nix/shuck.nix { }) # shell linter, formatter and lsp
              ruff # python linter and formatter
              rumdl # markdown linter and formatter
              statix # nix linter
              taplo # toml linter, formatter and lsp
              trivy # vulnerability scanner
              ty # python type checker and lsp
              uv # python package manager
              yamlfmt # yaml formatter
              zizmor # github actions checker
            ];
          };
        }
      );
    };
}
