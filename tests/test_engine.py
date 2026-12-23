import unittest

from sqlengine import Engine, SQLError


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = Engine()
        cls.engine.register("data/employees.csv")
        cls.engine.register("data/departments.csv")

    def rows(self, sql):
        return self.engine.query(sql)[1]

    def test_where_and_order(self):
        result = self.rows("SELECT name FROM employees "
                           "WHERE salary > 100000 ORDER BY salary DESC")
        self.assertEqual(result, [("Carol",), ("Alice",), ("Grace",)])

    def test_group_by_having(self):
        result = self.rows("SELECT dept_id, COUNT(*) AS n FROM employees "
                           "GROUP BY dept_id HAVING COUNT(*) > 2")
        self.assertEqual(result, [(1, 3)])

    def test_inner_join(self):
        result = self.rows(
            "SELECT e.name, d.dept_name FROM employees e "
            "JOIN departments d ON e.dept_id = d.id WHERE e.id = 2")
        self.assertEqual(result, [("Bob", "Sales")])

    def test_left_join_keeps_unmatched(self):
        result = self.rows(
            "SELECT d.dept_name FROM departments d "
            "LEFT JOIN employees e ON e.dept_id = d.id WHERE e.id IS NULL")
        self.assertEqual(result, [("Marketing",)])

    def test_null_handling(self):
        result = self.rows("SELECT COUNT(*), COUNT(salary) FROM employees")
        self.assertEqual(result, [(8, 7)])

    def test_predicates(self):
        result = self.rows(
            "SELECT name FROM employees WHERE name LIKE '%a%' "
            "AND salary BETWEEN 60000 AND 120000 AND city IN ('Austin', 'Chicago')")
        self.assertEqual(result, [("Dan",), ("Frank",), ("Grace",)])

    def test_optimizer(self):
        plan = self.engine.explain(
            "SELECT e.name FROM employees e JOIN departments d "
            "ON e.dept_id = d.id WHERE e.salary > 50 * 1000")
        self.assertIn("filter=(e.salary > 50000)", plan)
        self.assertIn("columns=['id']", plan)

    def test_errors(self):
        for sql in ("SELECT nope FROM employees",
                    "SELECT id FROM employees JOIN departments ON 1 = 1",
                    "SELECT name, COUNT(*) FROM employees",
                    "SELEC 1"):
            with self.assertRaises(SQLError):
                self.engine.query(sql)


if __name__ == "__main__":
    unittest.main()