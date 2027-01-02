import json

q = {int(i): p for i, p in (l.rstrip().split("\t") for l in open("questions.tsv"))}
cases = {
    i: [q[i] + ("\n" + open("production.csv").read() if 41 <= i <= 50 else "")]
    for i in [1, 2, 3, 4, 5, 7, 9, 10, 25, 43, 44, 45, 48, 78, 79, 91, 92, 99, 100]
}
cases[71] = [q[i] for i in range(71, 78)]
if __name__ == "__main__":
    print(json.dumps(cases))
