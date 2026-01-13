class DSLQuery:
    def __init__(self, analysis_type: str, target_field: str, group_by: str):
        self.analysis_type = analysis_type
        self.target_field = target_field
        self.group_by = group_by
        self.filters = {}
        self.pipeline = []
        self.is_duration_field = target_field == "SessionDuration"

    def filter(self, field: str, operator: str, value: Any):
        if operator not in ["eq", "gt", "gte", "lt", "lte", "ne"]:
            raise ValueError(f"Unsupported operator: {operator}")

        operator_map = {
            "eq": "$eq", "gt": "$gt", "gte": "$gte",
            "lt": "$lt", "lte": "$lte", "ne": "$ne"
        }
        if field not in self.filters:
            self.filters[field] = {}
        self.filters[field][operator_map[operator]] = value

    def is_numeric_field(self):
        pipeline = [
            {"$match": {**self.filters, f"data.{self.group_by}": {"$exists": True}}},
            {"$project": {"is_numeric": {"$in": [{"$type": f"$data.{self.group_by}"}, ["double", "int", "long"]]}}},
            {"$match": {"is_numeric": False}},
            {"$limit": 1}
        ]
        result = list(sessions_collection.aggregate(pipeline))
        return len(result) == 0

    def prepare_for_duration_analysis(self):
        try:
            self.pipeline.append({
                "$addFields": {
                    "duration_minutes": {
                        "$divide": [
                            {"$subtract": [
                                {"$toDate": "$data.Session.SessionEndTime"},
                                {"$toDate": "$data.Session.SessionStartTime"}
                            ]},
                            60000
                        ]
                    }
                }
            })
            return True
        except Exception as e:
            logger.error(f"Ошибка при подготовке анализа длительности сессии: {e}")
            return False

    def build(self, limit: Optional[int] = None):
        if self.filters:
            updated_filters = {f"data.{k}" if k not in ["game_id", "game_version", "user_id"] else k: v
                              for k, v in self.filters.items()}
            self.pipeline.append({"$match": updated_filters})

        if limit is not None:
            self.pipeline.append({"$sample": {"size": limit}})

        if self.is_duration_field:
            if not self.prepare_for_duration_analysis():
                return [{"$match": {"_id": None}}]
            actual_target_field = "duration_minutes"
        else:
            actual_target_field = f"data.{self.target_field}"

        is_numeric = self.is_numeric_field()
        if is_numeric:
            unique_count_pipeline = [
                {"$match": self.filters},
                {"$group": {"_id": f"$data.{self.group_by}"}},
                {"$counts": "unique_count"}
            ]
            unique_count_result = list(sessions_collection.aggregate(unique_count_pipeline))
            unique_count = unique_count_result[0]["unique_count"] if unique_count_result else 0

            if unique_count <= 5:
                self.pipeline.append({
                    "$addFields": {
                        "group": {"$toString": f"$data.{self.group_by}"}
                    }
                })
            else:
                min_max_pipeline = [
                    {"$match": self.filters},
                    {"$group": {"_id": None, "min_value": {"$min": f"$data.{self.group_by}"},
                                "max_value": {"$max": f"$data.{self.group_by}"}}}
                ]
                min_max = list(sessions_collection.aggregate(min_max_pipeline))
                if min_max and 'min_value' in min_max[0] and 'max_value' in min_max[0]:
                    min_val = min_max[0]['min_value']
                    max_val = min_max[0]['max_value']
                    if min_val == max_val:
                        self.pipeline.append({"$addFields": {"group": f"{int(min_val)}-{int(max_val)}"}})
                    else:
                        step = (max_val - min_val) / 5
                        boundaries = [int(min_val + i * step) for i in range(5)]
                        boundaries.append(int(max_val + 0.999))
                        boundaries[0] = int(min_val)
                        cases = [
                            {"case": {"$and": [{"$gte": [f"$data.{self.group_by}", boundaries[i]]},
                                               {"$lt": [f"$data.{self.group_by}", boundaries[i + 1]]}]},
                             "then": f"{boundaries[i]}-{boundaries[i + 1] - 1}"}
                            for i in range(4)
                        ] + [
                            {"case": {"$and": [{"$gte": [f"$data.{self.group_by}", boundaries[4]]},
                                               {"$lte": [f"$data.{self.group_by}", boundaries[5]]}]},
                             "then": f"{boundaries[4]}-{boundaries[5]}"}
                        ]
                        self.pipeline.append({
                            "$addFields": {
                                "group": {"$switch": {"branches": cases}}
                            }
                        })
                else:
                    self.pipeline.append({"$addFields": {"group": "No data"}})
        else:
            top_values_pipeline = [
                {"$match": self.filters},
                {"$group": {"_id": f"$data.{self.group_by}", "counts": {"$sum": 1}}},
                {"$sort": {"counts": -1}},
                {"$limit": 5}
            ]
            top_values = [doc['_id'] for doc in sessions_collection.aggregate(top_values_pipeline)]
            self.pipeline.append({
                "$addFields": {
                    "group": {
                        "$cond": {
                            "if": {"$in": [f"$data.{self.group_by}", top_values]},
                            "then": f"$data.{self.group_by}",
                            "else": "Others"
                        }
                    }
                }
            })

        if self.analysis_type == "max_value":
            self.pipeline.append({"$group": {"_id": "$group", "result": {"$max": f"${actual_target_field}"}}})
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "min_value":
            self.pipeline.append({"$group": {"_id": "$group", "result": {"$min": f"${actual_target_field}"}}})
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "average_value":
            self.pipeline.append(
                {"$group": {"_id": "$group", "sum": {"$sum": f"${actual_target_field}"}, "counts": {"$sum": 1}}})
            self.pipeline.append({"$project": {"_id": 1, "result": {"$divide": ["$sum", "$counts"]}}})
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "median_value":
            self.pipeline.extend([
                {"$group": {"_id": "$group", "values": {"$push": f"${actual_target_field}"}}},
                {"$project": {"_id": 1, "sortedValues": {"$sortArray": {"input": "$values", "sortBy": 1}},
                              "counts": {"$size": "$values"}}},
                {"$project": {
                    "_id": 1,
                    "result": {
                        "$cond": [
                            {"$eq": [{"$mod": ["$counts", 2]}, 0]},
                            {"$avg": [
                                {"$arrayElemAt": ["$sortedValues", {"$subtract": [{"$divide": ["$counts", 2]}, 1]}]},
                                {"$arrayElemAt": ["$sortedValues", {"$divide": ["$counts", 2]}]}
                            ]},
                            {"$arrayElemAt": ["$sortedValues", {"$floor": {"$divide": ["$counts", 2]}}]}
                        ]
                    }
                }}
            ])
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "mode_value":
            self.pipeline.extend([
                {"$group": {"_id": {"group": "$group", "value": f"${actual_target_field}"}, "counts": {"$sum": 1}}},
                {"$sort": {"_id.group": 1, "counts": -1}},
                {"$group": {"_id": "$_id.group", "modeValue": {"$first": "$_id.value"},
                            "modeCount": {"$first": "$counts"}}},
                {"$project": {"_id": 1, "result": "$modeValue", "counts": "$modeCount"}}
            ])
            self.pipeline.append({"$sort": {"_id": 1}})

        return self.pipeline