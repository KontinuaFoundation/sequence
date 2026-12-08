# Solve ax^2 + bx + c = 0 with the quadratic formula

def solve_quadratic(a, b, c):
    discriminant = b**2 - 4*a*c          # b^2 - 4ac decides how many roots
    if discriminant < 0:
        return []                        # no real roots
    elif discriminant == 0:
        return [round(-b / (2*a), 3)]    # one root at the vertex
    else:
        root = discriminant ** 0.5       # square root of the discriminant
        x1 = (-b + root) / (2*a)         # the + root
        x2 = (-b - root) / (2*a)         # the - root
        return [round(x1, 3), round(x2, 3)]

# The two equations solved by hand in this chapter
print(solve_quadratic(6, 8, -12))     # two roots: 0.897 and -2.23
print(solve_quadratic(72, -12, 1.2))  # no real roots

# Check the factoring examples: each entry is (a, b, c)
examples = [
    (1, 5, 6),     # x^2 + 5x + 6 = (x + 2)(x + 3)
    (6, 11, 4),    # 6x^2 + 11x + 4 = (3x + 4)(2x + 1)
    (1, 6, 9),     # x^2 + 6x + 9 = (x + 3)^2
    (1, 0, -16),   # x^2 - 16 = (x - 4)(x + 4)
]

for a, b, c in examples:
    print(a, b, c, "->", solve_quadratic(a, b, c))
