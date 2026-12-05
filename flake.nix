{
  description = "Local Python runtime for the math-worksheet mod";

  inputs.nixpkgs.url = "nixpkgs";

  outputs = { self, nixpkgs }:
    let
      # Intel Macs fall back to a virtual environment, since nixpkgs dropped them.
      systems = [ "x86_64-linux" "aarch64-linux" "aarch64-darwin" ];
      forEach = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
      # Poppler sits beside Python in the runtime, so the library reads PDFs with nothing else installed.
      withTools = pkgs: python: pkgs.buildEnv { name = "math-worksheet-runtime"; paths = [ python pkgs.poppler-utils ]; };
    in {
      packages = forEach (pkgs: {
        # What the worksheet server and the grader run on.
        default = withTools pkgs (pkgs.python3.withPackages (p: [ p.sympy p.mpmath p.pytest ]));
      } // nixpkgs.lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
        # Only for the browser tests in tests/test_browser.py.
        browserTests = withTools pkgs (pkgs.python3.withPackages (p: [ p.sympy p.mpmath p.pytest p.playwright ]));
        playwrightBrowsers = pkgs.playwright-driver.browsers;
      });
    };
}
