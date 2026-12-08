# Computing in Python: estimating limits with tables of values

# The function from the chapter: f(x) = (x^2 - 3x + 2) / (x^2 - 4x + 3)
def f(x):
    return (x**2 - 3*x + 2) / (x**2 - 4*x + 3)

# h is the distance from x = 1; each pass moves 10 times closer
for h in [0.1, 0.01, 0.001]:
    # Print f just left of 1 and just right of 1, rounded to 4 decimal places
    print(f"f({1 - h}) = {f(1 - h):.4f}    f({1 + h}) = {f(1 + h):.4f}")

print()  # Blank line between the two tables

# Estimate the limit of any function func as x approaches a
def estimate_limit(func, a):
    # Try four step sizes, each 10 times smaller than the last
    for h in [0.1, 0.01, 0.001, 0.0001]:
        left = func(a - h)   # value a distance h to the left of a
        right = func(a + h)  # value a distance h to the right of a
        # Print both values rounded to 4 decimal places
        print(f"h = {h}:   left {left:.4f}   right {right:.4f}")

# Pass the function f itself and the x-value 1
estimate_limit(f, 1)
