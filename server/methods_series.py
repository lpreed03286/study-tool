"""Bernoulli equations (Kreyszig 1.5), and the power series and Frobenius methods (5.1 and 5.3).

A series answer is a truncated sum, not a closed form, so it can't be substituted into the
ODE and come out zero. verify.py checks it the way a series is right: substituted into the
ODE, every power of x through the truncation must cancel exactly.
"""
from __future__ import annotations

import sympy as sp

from grade import dump
from methods import Method, NotApplicable, ODE, dy, expr_check, general_step, ivp_steps, make_step, plan, tex
from methods_extra import choice_step, text_step

SERIES_TERMS = 5  # a_0 .. a_5 for the power series method
FROBENIUS_TERMS = 4  # a_0 .. a_4 for each Frobenius solution


# --- Bernoulli ---------------------------------------------------------------

def _bernoulli_parts(ode: ODE) -> tuple[sp.Expr, sp.Expr, sp.Expr]:
    """p, g and a in y' + p(x) y = g(x) y^a."""
    y, y_prime = dy(0), dy(1)
    lead = sp.simplify(sp.diff(ode.residual, y_prime))
    if lead == 0 or lead.free_symbols & {y, y_prime}:
        raise NotApplicable("the ODE has to be linear in y'")
    rest = sp.expand(sp.simplify((ode.residual - lead * y_prime) / lead))
    if rest.has(y_prime):
        raise NotApplicable("the ODE has to be linear in y'")
    powers: dict = {}
    for term in sp.Add.make_args(rest):
        coefficient, part = term.as_independent(y, as_Add=False)
        if part == 1:
            exponent = sp.Integer(0)
        else:
            base, exponent = part.as_base_exp()
            if base != y or exponent.free_symbols:
                raise NotApplicable("each term has to be a power of y times a function of x")
        powers[exponent] = powers.get(exponent, 0) + coefficient
    powers = {k: sp.simplify(v) for k, v in powers.items() if sp.simplify(v) != 0}
    others = set(powers) - {1}
    if len(others) != 1 or 0 in others:
        raise NotApplicable("it isn't of the form y' + p(x) y = g(x) y^a with a other than 0 and 1")
    a = others.pop()
    if not (a.is_Integer and a >= 2):
        raise NotApplicable("this template takes a whole-number exponent a of 2 or more")
    return sp.simplify(powers.get(1, 0)), sp.simplify(-powers[a]), a


def build_bernoulli(spec: dict, notation: dict) -> dict:
    ode = ODE.parse(spec["statement"], spec.get("ic"))
    if ode.order != 1:
        raise NotApplicable("this method is for first-order ODEs")
    x, y = ode.x, dy(0)
    p, g, a = _bernoulli_parts(ode)
    if ode.ics and a != 2:
        raise NotApplicable("initial conditions are handled for a = 2, where y comes out explicitly")
    P, G = sp.simplify((1 - a) * p), sp.simplify((1 - a) * g)
    exponent = sp.integrate(P, x)
    mu = sp.simplify(sp.exp(exponent))
    integral = sp.integrate(sp.simplify(mu * G), x)
    if exponent.has(sp.Integral) or integral.has(sp.Integral):
        raise NotApplicable("an integral in this method has no closed form")
    if any(e.has(sp.log) or e.has(1 / x) for e in (p, g, mu)):
        ode.domain = "positive"
    c_name = notation.get("constant", "c")
    C = sp.Symbol(c_name)
    u_general = sp.simplify((integral + C) / mu)
    u_residual = dy(1) + P * dy(0) - G
    mu_tex = notation.get("mu", r"\mu")
    steps = [
        make_step(
            "identify", "identify_coefficients", "Identify $p$, $g$ and $a$",
            f"Write the ODE as $y' + p({x})\\,y = g({x})\\,y^a$. Give $p$, $g$ and $a$ as $p = \\dots,\\ g = \\dots,\\ a = \\dots$",
            f"p = {tex(p)},\\ g = {tex(g)},\\ a = {tex(a)}",
            {"kind": "assignments", "key": {"p": dump(p), "g": dump(g), "a": dump(a)}, "domain": ode.domain},
            "Divide by the coefficient of $y'$, then sort the terms by their power of $y$.",
            "$p$ multiplies $y$ on the left; $g$ multiplies the other power of $y$, moved to the right.",
        ),
        make_step(
            "reduce", "bernoulli_reduction", "Reduce to a linear ODE",
            f"Set $u = y^{{1-a}} = y^{{{tex(1 - a)}}}$. Then $u' + P({x})\\,u = G({x})$. Give $P$ and $G$ as $P = \\dots,\\ G = \\dots$",
            f"P = {tex(P)},\\ G = {tex(G)}",
            {"kind": "assignments", "key": {"P": dump(P), "G": dump(G)}, "domain": ode.domain},
            "Differentiate $u = y^{1-a}$ and use the ODE to replace $y'$.",
            "$u' = (1-a)y^{-a}y'$, which gives $u' + (1-a)p\\,u = (1-a)g$.",
        ),
        make_step(
            "mu", "integrating_factor", "Integrating factor",
            f"Find the integrating factor ${mu_tex}({x})$ for the ODE in $u$. No constant is needed.",
            f"{mu_tex} = {tex(mu)}",
            {"kind": "integrating_factor", "p": dump(P), "x": str(x), "aliases": [mu_tex.replace("\\", ""), "mu", "F", "I"],
             "domain": ode.domain},
            f"It's built from $P({x})$, not $p({x})$.",
            f"${mu_tex} = e^{{\\int P\\,d{x}}}$.",
        ),
        make_step(
            "u", "linear_solution", "Solve for $u$",
            f"Solve the linear ODE for $u({x})$, with the arbitrary constant ${c_name}$.",
            f"u = {tex(u_general)}",
            {"kind": "general_solution", "ode": dump(u_residual), "order": 1, "x": str(x), "aliases": ["u", "y"],
             "domain": ode.domain},
            f"Multiply by ${mu_tex}$, integrate, then divide by ${mu_tex}$.",
            f"$u = \\frac{{1}}{{{mu_tex}}}\\left(\\int {mu_tex} G\\,d{x} + {c_name}\\right)$.",
        ),
    ]
    if a == 2:
        y_general = sp.simplify(1 / u_general)
        steps.append(general_step(ode, y_general, "$y = u^{1/(1-a)} = 1/u$"))
        extra, y_ivp = ivp_steps(ode, y_general)
        return plan("bernoulli", ode, steps + extra, y_general, y_ivp)
    slope = sp.solve(ode.residual, dy(1))[0]
    ode.domain = "positive"
    steps.append(make_step(
        "general", "general_solution", "General solution",
        f"Write the general solution as $y^{{{tex(1 - a)}}} = \\dots$, or in another implicit form with one constant.",
        f"y^{{{tex(1 - a)}}} = {tex(u_general)}",
        {"kind": "implicit_solution", "slope": dump(slope), "x": str(x), "domain": ode.domain},
        "Undo the substitution.",
        f"$u = y^{{{tex(1 - a)}}}$, so set $y^{{{tex(1 - a)}}}$ equal to your $u$.",
    ))
    return plan("bernoulli", ode, steps, None, None, mu * y ** (1 - a) - integral - C, slope)


# --- Series: shared pieces ---------------------------------------------------

def _polynomial_coefficients(ode: ODE) -> tuple[sp.Poly, sp.Poly, sp.Poly]:
    """P y'' + Q y' + R y = 0 with polynomial P, Q, R and no common factor needed."""
    if ode.order != 2:
        raise NotApplicable("this method is for second-order ODEs")
    (r, q, p), g = ode.linear_form()
    if sp.simplify(g) != 0:
        raise NotApplicable("this template handles homogeneous ODEs only")
    x = ode.x
    parts = [sp.fraction(sp.cancel(sp.together(c))) for c in (p, q, r)]
    denominator = sp.lcm([d for _, d in parts])
    try:
        polys = [sp.Poly(sp.cancel(n * denominator / d), x) for n, d in parts]
    except sp.PolynomialError:
        raise NotApplicable("the coefficients have to be polynomials or rational functions of x")
    if any(c.free_symbols - {x} for poly in polys for c in poly.coeffs()):
        raise NotApplicable("unexpected symbols in the coefficients")
    return tuple(polys)


def _recursion(P: sp.Poly, Q: sp.Poly, R: sp.Poly, r: sp.Expr, n: sp.Symbol) -> tuple[sp.Expr, dict, int]:
    """lead(n) a_n + sum_d c_d(n) a_{n-d} = 0, from the coefficient of x^(n + r + s)."""
    pieces = []  # (shift of the power of x, coefficient as a function of the index k)
    for (i,), c in P.terms():
        pieces.append((i - 2, lambda k, c=c: c * (k + r) * (k + r - 1)))
    for (i,), c in Q.terms():
        pieces.append((i - 1, lambda k, c=c: c * (k + r)))
    for (i,), c in R.terms():
        pieces.append((i, lambda k, c=c: c))
    s = min(shift for shift, _ in pieces)
    lead, others = sp.Integer(0), {}
    for shift, f in pieces:
        d = shift - s
        if d == 0:
            lead += f(n)
        else:
            others[d] = others.get(d, 0) + f(n - d)
    return sp.expand(lead), {d: sp.factor(c) for d, c in sorted(others.items()) if sp.expand(c) != 0}, s


def _coefficients(lead, others, n, start: int, stop: int, known: dict) -> dict:
    values = dict(known)
    for k in range(start, stop + 1):
        bottom = lead.subs(n, k)
        if bottom == 0:
            raise NotApplicable(f"the recursion breaks down at n = {k}")
        top = sum(c.subs(n, k) * values.get(k - d, 0) for d, c in others.items() if k - d >= 0)
        values[k] = sp.simplify(-top / bottom)
    return values


def _recursion_tex(lead, others, n, name: str = "a") -> str:
    def index(d):
        return f"{name}_{{n-{d}}}" if d else f"{name}_n"
    def term(c, d):
        if c == 1:
            return index(d)
        if c == -1:
            return f"-{index(d)}"
        return f"\\left({tex(c)}\\right){index(d)}"
    top = " + ".join(term(c, d) for d, c in others.items()).replace("+ -", "- ") or "0"
    return f"{name}_n = -\\frac{{{top}}}{{{tex(sp.factor(lead))}}}"


def shifted_sum_tex(lead, others, n, s: int, r=0, name: str = "a", rhs: str = "0") -> str:
    """The substituted ODE as one sum over x^(n + r), re-indexed from the coefficient of x^(n + r + s)."""
    def index(offset):
        return f"{name}_n" if offset == 0 else f"{name}_{{n{'+' if offset > 0 else '-'}{abs(offset)}}}"
    def term(c, offset):
        c = sp.factor(c.subs(n, n - s))
        if c == 1:
            return index(offset)
        if c == -1:
            return f"-{index(offset)}"
        return (f"\\left({tex(c)}\\right)" if c.is_Add else tex(c)) + index(offset)
    inside = " + ".join([term(lead, -s)] + [term(c, -s - d) for d, c in others.items()]).replace("+ -", "- ")
    power = tex(n + r)
    return f"\\sum_{{n=0}}^{{\\infty}} \\left[{inside}\\right]x^{{{power}}} = {rhs}"


def shift_step(step_id: str, label: str, substitute: str, power: str, answer: str) -> dict:
    return text_step(
        step_id, "series_index_shift", label,
        f"Substitute {substitute} into the ODE and shift indices so every sum shows ${power}$. Write the ODE as one sum "
        f"$\\sum [\\;\\dots\\;]\\,{power}$ equal to the right side. Just the combined sum here; the recursion is the next part.",
        f"${answer}$, where any coefficient with a negative index is $0$. The sum starts at $n = 0$: starting it later drops "
        "the lowest powers, which is right only if those terms are written out separately. Writing the first terms separately, or using a "
        "different letter for the index, is also right.",
        [], "Multiply each power of $x$ in the coefficients into its sum first, then shift each index so the powers match.",
        "If a sum shows $x^{n-2}$, replace $n$ by $n+2$ (and its starting value) to make it show $x^n$.",
    )


def series_plan(method_id: str, ode: ODE, steps: list[dict], solutions: list[dict]) -> dict:
    return {"kind": "series", "method": method_id, "x": str(ode.x), "order": ode.order, "residual": dump(ode.residual),
            "domain": ode.domain, "ics": [], "steps": steps, "general": None, "ivp": None,
            "series": solutions}


# --- Power series method -----------------------------------------------------

def build_power_series(spec: dict, notation: dict) -> dict:
    ode = ODE.parse(spec["statement"])
    if spec.get("ic"):
        raise NotApplicable("this template finds the general series; leave out initial conditions")
    x = ode.x
    P, Q, R = _polynomial_coefficients(ode)
    if P.eval(0) == 0:
        raise NotApplicable("x = 0 is a singular point, so use the Frobenius method")
    n = sp.Symbol("n")
    lead, others, shift = _recursion(P, Q, R, sp.Integer(0), n)
    a = [sp.Symbol(f"a_{k}") for k in range(SERIES_TERMS + 1)]
    values = _coefficients(lead, others, n, 2, SERIES_TERMS, {0: a[0], 1: a[1]})
    series = sp.expand(sum(values[k] * x**k for k in range(SERIES_TERMS + 1)))
    wanted = {f"a_{k}": dump(values[k]) for k in range(2, SERIES_TERMS + 1)}
    steps = [
        shift_step("shift", "Shift to one power of $x$", "$y = \\sum_{n=0}^{\\infty} a_n x^n$, $y'$ and $y''$", "x^n",
                   shifted_sum_tex(lead, others, n, shift)),
        text_step(
            "recursion", "series_recursion", "The recursion",
            "Set the bracket (the coefficient of each power of $x$) to zero and solve for the highest-index coefficient.",
            f"For $n \\ge 2$: ${_recursion_tex(lead, others, n)}$. "
            "An equivalent form such as $a_{s+2}$ in terms of $a_{s+1}, a_s$ (index shifted by 2) is also right.",
            [], "Each coefficient of the sum has to be zero on its own.",
            "Move every lower-index term to the other side and divide by the factor in front of the highest-index one.",
        ),
        make_step(
            "coefficients", "series_coefficients", "The first coefficients",
            f"Use the recursion to find ${', '.join(f'a_{k}' for k in range(2, SERIES_TERMS + 1))}$ in terms of $a_0$ and $a_1$. "
            "Write them as $a_2 = \\dots$, and so on.",
            ",\\ ".join(f"a_{k} = {tex(values[k])}" for k in range(2, SERIES_TERMS + 1)),
            {"kind": "assignments", "key": wanted},
            "Start from $n = 2$ and work up one coefficient at a time.",
            "$a_0$ and $a_1$ stay arbitrary; every later coefficient depends on them.",
        ),
        make_step(
            "series", "series_solution", "The series solution",
            f"Write $y$ through the $x^{SERIES_TERMS}$ term, in terms of $a_0$ and $a_1$, ending with $+ \\dots$ since the series keeps going.",
            f"y = {tex(sp.collect(series, [a[0], a[1]]))}",
            expr_check(series, aliases=["y"], truncated=True),
            "Substitute your coefficients into $a_0 + a_1 x + a_2 x^2 + \\dots$",
            "Grouping it as $a_0(\\dots) + a_1(\\dots)$ shows the two basis solutions.",
        ),
    ]
    return series_plan("power_series", ode, steps, [{"series": dump(series), "r": dump(0), "terms": SERIES_TERMS, "shift": shift}])


# --- Frobenius method --------------------------------------------------------

CASES = {1: "Case 1: distinct roots not differing by an integer", 2: "Case 2: a double root",
         3: "Case 3: roots differing by an integer"}


def build_frobenius(spec: dict, notation: dict) -> dict:
    ode = ODE.parse(spec["statement"])
    if spec.get("ic"):
        raise NotApplicable("this template finds the series basis; leave out initial conditions")
    x = ode.x
    P, Q, R = _polynomial_coefficients(ode)
    if P.eval(0) != 0:
        raise NotApplicable("x = 0 is an ordinary point, so use the power series method")
    b = sp.cancel(x * Q.as_expr() / P.as_expr())
    c = sp.cancel(x**2 * R.as_expr() / P.as_expr())
    if any(sp.denom(e).subs(x, 0) == 0 for e in (b, c)):
        raise NotApplicable("x = 0 isn't a regular singular point")
    b0, c0 = sp.simplify(b.subs(x, 0)), sp.simplify(c.subs(x, 0))
    r = sp.Symbol("r")
    indicial = sp.expand(r * (r - 1) + b0 * r + c0)
    roots = sp.roots(sp.Poly(indicial, r))
    root_list = sorted((v for v, m in roots.items() for _ in range(m)), key=lambda v: sp.re(v), reverse=True)
    if len(root_list) != 2 or not all(v.is_rational for v in root_list):
        raise NotApplicable("the indicial roots have to be rational for this template")
    r1, r2 = root_list
    case = 2 if r1 == r2 else 3 if (r1 - r2).is_integer else 1
    ode.domain = "positive"
    n = sp.Symbol("n")
    steps = [
        make_step(
            "singular", "regular_singular_point", "Regular singular point",
            "Write the ODE as $y'' + \\frac{b(x)}{x}y' + \\frac{c(x)}{x^2}y = 0$. Give $b_0 = b(0)$ and $c_0 = c(0)$ as "
            "$b_0 = \\dots,\\ c_0 = \\dots$",
            f"b_0 = {tex(b0)},\\ c_0 = {tex(c0)}",
            {"kind": "assignments", "key": {"b_0": dump(b0), "c_0": dump(c0)}},
            "Divide by the coefficient of $y''$ first.",
            "$b(x) = x \\cdot (\\text{coefficient of } y')$ and $c(x) = x^2 \\cdot (\\text{coefficient of } y)$, after dividing.",
        ),
        make_step(
            "indicial", "indicial_equation", "Indicial equation",
            "Write the indicial equation in $r$.",
            f"{tex(indicial)} = 0",
            {"kind": "equation", "key_lhs": dump(indicial), "key_rhs": dump(0), "any_variable": "r"},
            "Substitute $y = x^r(a_0 + a_1 x + \\dots)$ and keep the lowest power of $x$.",
            "$r(r-1) + b_0 r + c_0 = 0$.",
        ),
        make_step(
            "roots", "indicial_roots", "Indicial roots",
            "Find the roots. List a double root twice.",
            ", ".join(tex(v) for v in root_list),
            {"kind": "roots", "key": [dump(v) for v in root_list]},
            "Factor, or use the quadratic formula.",
            "Call the larger one $r_1$.",
        ),
        choice_step(
            "case", "frobenius_case", "Which case?",
            "Which case of the Frobenius method is this?", CASES[case], list(CASES.values()),
            "Compare the two roots.", "Equal roots, roots differing by an integer, or neither.",
            facts=f"The roots are {r1} and {r2}.",
        ),
    ]
    solutions = []
    for label, root, letter in ((1, r1, "a"), (2, r2, "A")):
        if label == 2 and case != 1:
            break
        lead, others, shift = _recursion(P, Q, R, root, n)
        names = [sp.Symbol(f"{letter}_{k}") for k in range(FROBENIUS_TERMS + 1)]
        values = _coefficients(lead, others, n, 1, FROBENIUS_TERMS, {0: names[0]})
        series = sum(values[k] * x ** (k + root) for k in range(FROBENIUS_TERMS + 1))
        root_tex = f"r_{label} = {tex(root)}"
        power = f"x^{{{tex(n + root)}}}"
        steps += [
            shift_step(f"shift{label}", f"Shift to one power of $x$ for ${root_tex}$",
                       f"$y = \\sum {letter}_n {power}$ (that is, $r = {tex(root)}$), $y'$ and $y''$", power,
                       shifted_sum_tex(lead, others, n, shift, root, letter)),
            text_step(
                f"recursion{label}", "series_recursion", f"Recursion for ${root_tex}$",
                f"Set the bracket to zero and solve for ${letter}_n$.",
                f"For ${root_tex}$ and $n \\ge 1$: ${_recursion_tex(lead, others, n, letter)}$. An equivalent indexing is also right.",
                [], "Each coefficient of the sum has to be zero on its own.",
                f"Move the lower-index terms to the other side and divide by the factor in front of ${letter}_n$.",
            ),
            make_step(
                f"coefficients{label}", "series_coefficients", f"Coefficients for ${root_tex}$",
                f"Find ${', '.join(f'{letter}_{k}' for k in range(1, FROBENIUS_TERMS + 1))}$ in terms of ${letter}_0$.",
                ",\\ ".join(f"{letter}_{k} = {tex(values[k])}" for k in range(1, FROBENIUS_TERMS + 1)),
                {"kind": "assignments", "key": {f"{letter}_{k}": dump(values[k]) for k in range(1, FROBENIUS_TERMS + 1)},
                 "domain": "positive"},
                f"Start at $n = 1$; ${letter}_0$ stays arbitrary.",
                "Apply the recursion one step at a time.",
            ),
            make_step(
                f"solution{label}", "series_solution", f"Solution $y_{label}$",
                f"Write $y_{label}$ through the $x^{{{tex(FROBENIUS_TERMS + root)}}}$ term, in terms of ${letter}_0$, ending with $+ \\dots$ if the series keeps going.",
                f"y_{label} = {tex(sp.Mul(*[f for f in (names[0], x**root) if f != 1], sp.expand(series / (names[0] * x**root)), evaluate=False))}",
                expr_check(series, aliases=[f"y_{label}", "y"], domain="positive", truncated=True),
                f"$y_{label} = x^{{{tex(root)}}}({letter}_0 + {letter}_1 x + \\dots)$.",
                "Multiply the power of $x$ into each term, or leave it factored out.",
            ),
        ]
        solutions.append({"series": dump(series), "r": dump(root), "terms": FROBENIUS_TERMS, "shift": shift})
    if case != 1:
        form = ("y_2 = y_1 \\ln x + x^{r_1}(A_1 x + A_2 x^2 + \\dots)" if case == 2
                else "y_2 = k\\,y_1 \\ln x + x^{r_2}(A_0 + A_1 x + A_2 x^2 + \\dots), where k may be zero")
        steps.append(text_step(
            "second_form", "series_second_solution", "Form of the second solution",
            "What form does a second, independent solution $y_2$ take in this case?",
            f"This is {CASES[case]} (roots {tex(r1)} and {tex(r2)}), so ${form}$.", [],
            "The case decides whether a logarithm appears.", "Kreyszig's Frobenius theorem lists the form for each case.",
        ))
    return series_plan("frobenius", ode, steps, solutions)


METHODS = [
    Method(
        "bernoulli", "Bernoulli equations",
        "Identify p, g and a, reduce with u = y^(1-a) to a linear ODE, integrating factor, solve for u, back to y.",
        "y' + p(x) y = g(x) y^a with a whole number a of 2 or more and closed-form integrals; initial conditions when a = 2",
        "a = 2 gives y explicitly; larger a gives the implicit form y^(1-a) = u, with no initial-condition step",
        ["identify_coefficients", "bernoulli_reduction", "integrating_factor", "linear_solution", "general_solution",
         "apply_initial_condition"],
        build_bernoulli,
        [{"statement": "y'+y=y^2", "ic": ["y(0)=\\frac{1}{2}"]}, {"statement": "y'-y=-y^2"}, {"statement": "y'+y=y^3"}],
    ),
    Method(
        "power_series", "Power series method",
        "Recursion from y = sum a_n x^n, the first coefficients from a_0 and a_1, and the series through x^5.",
        "second-order linear homogeneous ODEs with polynomial (or rational) coefficients and an ordinary point at x = 0 (Kreyszig 5.1)",
        "about x = 0 only; homogeneous; no initial conditions; the recursion is judged by Claude against SymPy's",
        ["series_index_shift", "series_recursion", "series_coefficients", "series_solution"],
        build_power_series,
        [{"statement": "y''+y=0"}, {"statement": "y''-xy=0"}, {"statement": "(1-x^2)y''-2xy'+2y=0"}],
    ),
    Method(
        "frobenius", "Frobenius method",
        "Regular singular check, indicial equation and roots, which case, recursion, coefficients and y_1 "
        "(and y_2 in Case 1), with the form of y_2 in Cases 2 and 3.",
        "second-order linear homogeneous ODEs with polynomial (or rational) coefficients and a regular singular point "
        "at x = 0 with rational indicial roots (Kreyszig 5.3)",
        "about x = 0 only; homogeneous; no initial conditions; Cases 2 and 3 ask for the form of y_2 rather than "
        "computing its logarithmic series",
        ["regular_singular_point", "indicial_equation", "indicial_roots", "frobenius_case", "series_index_shift", "series_recursion",
         "series_coefficients", "series_solution", "series_second_solution"],
        build_frobenius,
        [{"statement": "2xy''+y'+y=0"}, {"statement": "x^2y''+xy'+(x^2-\\frac{1}{4})y=0"},
         {"statement": "x^2y''+xy'+x^2y=0"}],
    ),
]
