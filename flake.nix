{
  description = "Local Python runtime for the math-worksheet mod";

  inputs.nixpkgs.url = "nixpkgs";

  outputs = { self, nixpkgs }:
    let
      # Intel Macs fall back to a virtual environment, since nixpkgs dropped them.
      systems = [ "x86_64-linux" "aarch64-linux" "aarch64-darwin" ];
      forEach = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in {
      packages = forEach (pkgs: {
        # What the worksheet server and the grader run on.
        default = pkgs.python3.withPackages (p: [ p.sympy p.mpmath p.pytest ]);
      } // nixpkgs.lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
        # Only for the browser tests in tests/test_browser.py.
        browserTests = pkgs.python3.withPackages (p: [ p.sympy p.mpmath p.pytest p.playwright ]);
        playwrightBrowsers = pkgs.playwright-driver.browsers;
      });
    };
}
